"""Build db/app.sqlite from data/raw + data/reference.

Run:  .venv/bin/python -I tools/build_db.py
Never reads data/eval/ (ground truth is for evaluation only).
Invoice fields are parsed from the PDF text, not from filenames.
"""
import contextlib
import json
import re
import sqlite3
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader

from contract_checker.observability import event, span

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
REF = ROOT / "data" / "reference"
DB = ROOT / "db" / "app.sqlite"
LOG = ROOT / "db" / "build_log.txt"

log_lines = []


def log(msg):
    print(msg)
    log_lines.append(msg)


# ---------------------------------------------------------------- schema
SCHEMA = """
CREATE TABLE documents(
  doc_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN('contract','amendment','invoice')),
  filename TEXT NOT NULL, party_a TEXT, party_b TEXT, effective_date TEXT,
  page_count INTEGER NOT NULL, is_synthetic INTEGER NOT NULL);
CREATE TABLE pages(
  doc_id TEXT NOT NULL REFERENCES documents(doc_id), page_no INTEGER NOT NULL,
  text TEXT NOT NULL, PRIMARY KEY(doc_id, page_no));
CREATE TABLE contract_chunks(
  chunk_id INTEGER PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(doc_id),
  page_no INTEGER NOT NULL, section_hint TEXT, text TEXT NOT NULL);
CREATE VIRTUAL TABLE contract_chunks_fts USING fts5(
  text, content='contract_chunks', content_rowid='chunk_id');
CREATE TABLE amendments(
  amendment_id TEXT PRIMARY KEY, contract_id TEXT NOT NULL REFERENCES documents(doc_id),
  effective_date TEXT, summary TEXT, doc_id TEXT NOT NULL REFERENCES documents(doc_id));
CREATE TABLE rates(
  contract_id TEXT NOT NULL REFERENCES documents(doc_id), item_code TEXT NOT NULL, description TEXT,
  unit TEXT, amount REAL, valid_from TEXT, valid_to TEXT,
  source_doc TEXT NOT NULL REFERENCES documents(doc_id), source_page INTEGER NOT NULL);
CREATE TABLE invoices(
  invoice_id TEXT PRIMARY KEY, contract_id_hint TEXT, seller TEXT, buyer TEXT,
  invoice_date TEXT, due_date TEXT, service_month TEXT, printed_total_cents INTEGER,
  filename TEXT NOT NULL,
  subtotal_cents INTEGER, tax_cents INTEGER, page_count INTEGER, doc_id TEXT REFERENCES documents(doc_id));
CREATE TABLE invoice_lines(
  invoice_id TEXT NOT NULL REFERENCES invoices(invoice_id), line_no INTEGER NOT NULL,
  code TEXT, description TEXT, qty REAL, unit_price_cents REAL, amount_cents INTEGER,
  PRIMARY KEY(invoice_id, line_no));
"""
# Notes: unit_price_cents is REAL because some unit prices are fractional cents ($0.075 = 7.5c).
# Extra columns beyond the spec on invoices: subtotal_cents, tax_cents, page_count, doc_id.


def read_pages(path):
    return [(p.extract_text() or "").replace("\xa0", " ") for p in PdfReader(str(path)).pages]


def cents(s):
    s = s.replace("$", "").replace(",", "")
    return int((Decimal(s) * 100).to_integral_value())


def month_to_iso(s):
    m = re.match(r"([A-Za-z]+) (\d{4})", s)
    d = date.fromisoformat  # noqa
    names = ["january", "february", "march", "april", "may", "june", "july", "august",
             "september", "october", "november", "december"]
    return f"{m[2]}-{names.index(m[1].lower()) + 1:02d}"


# ---------------------------------------------------------------- contracts
CONTRACTS = {
    # doc_id: (filename, party_a, party_b, effective_date)
    "R": ("Reynolds_TSA_real.pdf", "Reynolds Group Holdings Inc. (RGHI)",
          "Reynolds Consumer Products Inc. (RCP)", "2020-02-04"),
    "O": ("OFG_Metavante_real.pdf", "Metavante Corporation",
          "Oriental Financial Group Inc.", "2007-11-05"),
}
AMEND = {
    # doc_id: (filename, contract_id)
    "R_A1": ("Reynolds_amendment_1_synthetic.pdf", "R"),
    "R_A2": ("Reynolds_amendment_2_synthetic.pdf", "R"),
    "O_A1": ("OFG_amendment_1_synthetic.pdf", "O"),
    "O_A2": ("OFG_amendment_2_synthetic.pdf", "O"),
}

HEAD_RE = re.compile(
    r"^(?:(?:ARTICLE|EXHIBIT|SCHEDULE|Section)\s+\S+.*|\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+[A-Z][A-Za-z].*|\d{1,2}\.\s+[A-Z][A-Z ,&/-]{3,})$")


def toks(s):
    return max(1, len(s) // 4)  # rough: 4 chars per token


def chunk_contract(doc_id, pages, target_min=300, hard_max=500):
    """Greedy clause chunker. New chunk at a heading once >= target_min tokens;
    forced split at hard_max. page_no = page of the chunk's first line."""
    chunks, cur, cur_page, hint, cur_hint = [], [], None, "", ""

    def flush():
        nonlocal cur, cur_page
        text = "\n".join(cur).strip()
        if text:
            chunks.append((doc_id, cur_page, cur_hint, text))
        cur, cur_page = [], None

    for pno, text in enumerate(pages, 1):
        for line in text.splitlines():
            line = line.rstrip()
            if not line.strip():
                continue
            is_head = bool(HEAD_RE.match(line.strip())) and len(line) < 140
            size = toks("\n".join(cur))
            if cur and ((is_head and size >= target_min) or size + toks(line) > hard_max):
                flush()
            if is_head:
                hint = line.strip()[:100]
            if not cur:
                cur_page, cur_hint = pno, hint
            cur.append(line)
    flush()
    return chunks


# ---------------------------------------------------------------- invoices
LINE_RE = re.compile(r"^(?P<code>\S+) (?P<desc>.+?) (?P<qty>-?[\d,]+(?:\.\d+)?) "
                     r"(?P<unit>-?\$[\d,]+\.\d+) (?P<amt>-?\$[\d,]+\.\d+)$")


def parse_invoice(pages):
    full = "\n".join(pages)
    lines = [l.strip() for l in full.splitlines()]
    out = {}

    def grab(pat, flags=0):
        m = re.search(pat, full, flags)
        return m.group(1).strip() if m else None

    out["number"] = grab(r"Invoice No:\s*(\S+)")
    out["invoice_date"] = grab(r"Invoice date:\s*(\d{4}-\d{2}-\d{2})")
    out["due_date"] = grab(r"Due date:\s*(\d{4}-\d{2}-\d{2})")
    sm = grab(r"Service month:\s*([A-Za-z]+ \d{4})")
    out["service_month"] = month_to_iso(sm) if sm else None
    # seller = first line after "Service month", buyer = first line after "Bill to:"
    try:
        out["seller"] = lines[next(i for i, l in enumerate(lines) if l.startswith("Service month:")) + 1]
        out["buyer"] = lines[next(i for i, l in enumerate(lines) if l.startswith("Bill to:")) + 1]
    except StopIteration:
        out["seller"] = out["buyer"] = None
    for key, pat in (("subtotal", r"Subtotal:\s*(\$[\d,]+\.\d{2})"),
                     ("total", r"TOTAL DUE:\s*(\$[\d,]+\.\d{2})")):
        v = grab(pat)
        out[key] = cents(v) if v else None
    tax = grab(r"(?:Sales and services tax[^\n:]*|Taxes):\s*(\$[\d,]+\.\d{2})")
    out["tax"] = cents(tax) if tax else 0

    rows, in_table = [], False
    for l in lines:
        if l.startswith("CODE DESCRIPTION"):
            in_table = True
            continue
        if l.startswith(("Subtotal:", "Third-party invoice")):
            in_table = l.startswith("Third-party")
            if l.startswith("Subtotal:"):
                break
            continue
        if not in_table:
            continue
        m = LINE_RE.match(l)
        if m:
            rows.append((m["code"], m["desc"], float(m["qty"].replace(",", "")),
                         float(Decimal(m["unit"].replace("$", "").replace(",", "")) * 100),
                         cents(m["amt"])))
    out["lines"] = rows
    return out


# ---------------------------------------------------------------- rates
def find_page(pages, pattern, lo=1, hi=None):
    hi = hi or len(pages)
    for i in range(lo - 1, hi):
        if re.search(pattern, pages[i]):
            return i + 1
    raise LookupError(f"pattern {pattern!r} not found in pages {lo}-{hi}")


def build_rates(rt, pg, amend_pages):
    rows = []
    r = rt["reynolds"]
    r_term = r["term"]
    desc = {}
    for line in amend_pages["R_A1"][0].splitlines():
        m = re.match(r"^(G\d+\.\d+\.\d+) (.+?): 2020 fee", line)
        if m:
            desc[m[1]] = m[2]
    for code, v in r["monthly_fees_usd"].items():
        p20 = find_page(pg["R"], re.escape(code) + r"(?!\d)", 22, 30)
        d = desc.get(code, code)
        end21 = r_term[1]
        d21 = d
        if v["terminated_from"]:
            end21 = (date.fromisoformat(v["terminated_from"]) - timedelta(days=1)).isoformat()
            d21 = f"{d} (terminated from {v['terminated_from']} per Amendment 2)"
        rows.append(("R", code, d, "month", v["fee_2020"], r_term[0], "2020-12-31", "R", p20))
        rows.append(("R", code, d21, "month", v["fee_2021"], "2021-01-01", end21, "R_A1", 1))
    hp = find_page(pg["R"], r"Project Manager at \$150", 26, 31)
    cp = find_page(pg["R"], r"IT Consulting Services at \$200", 26, 31)
    labels = {"PM": ("G1.4.1 Project Manager", hp), "SR": ("G1.4.1 Senior Engineer", hp),
              "JR": ("G1.4.1 Junior Engineer", hp), "CO": ("G1.4.2 IT Consulting Services", cp)}
    for k, amt in r["hourly_rates_usd"].items():
        rows.append(("R", f"HR-{k}", labels[k][0], "hour", amt, r_term[0], r_term[1], "R", labels[k][1]))
    fp = find_page(pg["R"], r"3,500", 26, 31)
    rows.append(("R", "FREE-LABOUR-HOURS", "Free internal labour hours (cumulative across invoices, G1.4.x)",
                 "hours", r["free_labour_hours"], r_term[0], r_term[1], "R", fp))

    o = rt["ofg"]
    t0, t1 = o["term"]
    p47 = find_page(pg["O"], r"Monthly Web site Hosting Fee")
    pm = find_page(pg["O"], r"MasterCard charges a fee")
    rows += [
        ("O", "SC-01", "Web site hosting fee (credit and debit)", "month", o["hosting_per_month_usd"], t0, t1, "O", p47),
        ("O", "SC-03", "Authentication fee per attempt", "attempt", float(o["auth_fee_per_attempt"]), t0, t1, "O", p47),
        ("O", "SC-04", "After-hours cardholder support (optional)", "month", o["after_hours_per_month_usd"], t0, t1, "O", p47),
        ("O", "SC-05", "Set-up fee per scheduled implementation", "once", o["setup_usd"], t0, t1, "O", p47),
        ("O", "SC-06", "HTML conversion fee per document", "document", o["html_per_doc_usd"], t0, t1, "O", p47),
        ("O", "SC-07", "Change request - first item", "request", o["change_request_usd"]["first"], t0, t1, "O", p47),
        ("O", "SC-08", "Change request - each subsequent item", "item", o["change_request_usd"]["subsequent"], t0, t1, "O", p47),
        ("O", "SC-09", "MasterCard annual fee, fewer than 50,000 cards", "year", o["mastercard_annual_usd"]["under_50000"], t0, t1, "O", pm),
        ("O", "SC-09", "MasterCard annual fee, 50,000 or more cards", "year", o["mastercard_annual_usd"]["at_least_50000"], t0, t1, "O", pm),
    ]
    # user fee versions (second version comes from Amendment 1)
    uf = o["user_fee_per_card"]
    for i, v in enumerate(uf):
        end = (date.fromisoformat(uf[i + 1]["from_date"]) - timedelta(days=1)).isoformat() if i + 1 < len(uf) else t1
        src, sp = ("O", p47) if i == 0 else ("O_A1", 1)
        rows.append(("O", "SC-02", "User fee per card per month", "card-month", float(v["rate"]), v["from_date"], end, src, sp))
    al = [a for a in o["auth_free_allowance"] if a["n"] > 0]
    for a in al:
        rows.append(("O", "SC-03-FREE", "Free authentication attempts per month", "attempts/month",
                     a["n"], a["from_date"], t1, "O_A2", 1))
    return rows


# ---------------------------------------------------------------- main
def main():
    with span("build_database"):
        _build()


def has_ingested_data() -> bool:
    """Anything a rebuild from data/raw could not recreate."""
    if not DB.exists():
        return False
    with contextlib.closing(sqlite3.connect(DB)) as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return any(con.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
                   for t in ("ingested_files", "contract_proposals", "audit_results") if t in tables)


def _build():
    if has_ingested_data() and "--force" not in sys.argv:
        raise SystemExit("the database holds ingested contracts or results; rebuilding would erase them. "
                         "Use --force if that is what you want.")
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    pg = {}  # doc_id -> pages
    no_text = []

    def add_doc(doc_id, kind, path, a, b, eff, synth):
        with span("parse_document", doc_id=doc_id, kind=kind, file=path.name) as out:
            pages = read_pages(path)
            out.update(pages=len(pages), pages_without_text=sum(not t.strip() for t in pages))
        pg[doc_id] = pages
        con.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?)",
                    (doc_id, kind, path.name, a, b, eff, len(pages), synth))
        for i, t in enumerate(pages, 1):
            con.execute("INSERT INTO pages VALUES(?,?,?)", (doc_id, i, t))
            if not t.strip():
                no_text.append((doc_id, i))
        return pages

    # contracts + chunks
    for cid, (fn, a, b, eff) in CONTRACTS.items():
        pages = add_doc(cid, "contract", RAW / "contracts" / fn, a, b, eff, 0)
        ch = chunk_contract(cid, pages)
        con.executemany("INSERT INTO contract_chunks(doc_id,page_no,section_hint,text) VALUES(?,?,?,?)", ch)
        sizes = sorted(toks(c[3]) for c in ch)
        log(f"[chunks] {cid}: {len(ch)} chunks, tokens min/median/max = {sizes[0]}/{sizes[len(sizes)//2]}/{sizes[-1]}")
    con.execute("INSERT INTO contract_chunks_fts(rowid,text) SELECT chunk_id,text FROM contract_chunks")

    # amendments
    for did, (fn, cid) in AMEND.items():
        pages = add_doc(did, "amendment", RAW / "amendments" / fn,
                        CONTRACTS[cid][1], CONTRACTS[cid][2], None, 1)
        text = "\n".join(pages)
        m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
        eff = m[1] if m else None
        title = text.splitlines()[0].strip()
        clauses = [l for l in text.splitlines() if re.match(r"^A\d\.\d", l)]
        summary = title + " | " + " ".join(clauses[:3])
        con.execute("UPDATE documents SET effective_date=? WHERE doc_id=?", (eff, did))
        con.execute("INSERT INTO amendments VALUES(?,?,?,?,?)", (did, cid, eff, summary[:600], did))

    # rates
    rt = json.load(open(REF / "rate_tables.json"))
    rows = build_rates(rt, pg, pg)
    con.executemany("INSERT INTO rates VALUES(?,?,?,?,?,?,?,?,?)", rows)
    log(f"[rates] {len(rows)} rows")

    # invoices
    failed = []
    n_ok = 0
    for path in sorted((RAW / "invoices").glob("*.pdf")):
        with span("parse_document", kind="invoice", file=path.name) as out:
            pages = read_pages(path)
            out["pages"] = len(pages)
        try:
            inv = parse_invoice(pages)
            need = ["number", "invoice_date", "due_date", "service_month", "seller", "buyer", "subtotal", "total"]
            miss = [k for k in need if inv.get(k) in (None, "")]
            if miss or not inv["lines"]:
                raise ValueError(f"missing {miss}, lines={len(inv['lines'])}")
            doc_id = "INV:" + inv["number"]
            con.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?)",
                        (doc_id, "invoice", path.name, inv["seller"], inv["buyer"], inv["invoice_date"], len(pages), 1))
            for i, t in enumerate(pages, 1):
                con.execute("INSERT INTO pages VALUES(?,?,?)", (doc_id, i, t))
            con.execute("INSERT INTO invoices VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (inv["number"], None, inv["seller"], inv["buyer"], inv["invoice_date"], inv["due_date"],
                         inv["service_month"], inv["total"], path.name, inv["subtotal"], inv["tax"], len(pages), doc_id))
            for n, ln in enumerate(inv["lines"], 1):
                con.execute("INSERT INTO invoice_lines VALUES(?,?,?,?,?,?,?)", (inv["number"], n, *ln))
            n_ok += 1
        except Exception as e:  # report, don't abort
            failed.append((path.name, repr(e)))
            event("parse_failed", file=path.name, error=repr(e))
    log(f"[invoices] parsed {n_ok}/50 ok; failed: {len(failed)}")
    for f, e in failed:
        log(f"  FAILED {f}: {e}")
    log(f"[no text layer] {len(no_text)} pages: " + ", ".join(f"{d} p{p}" for d, p in no_text))
    con.commit()
    con.close()
    LOG.write_text("\n".join(log_lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
