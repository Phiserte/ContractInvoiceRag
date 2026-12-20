"""Verify db/app.sqlite. Run: .venv/bin/python -I tools/verify_db.py
Reads data/eval/ground_truth.json (evaluation only) to cross-check printed totals."""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
con = sqlite3.connect(ROOT / "db" / "app.sqlite")
gt = {Path(r["file"]).name: r for r in json.load(open(ROOT / "data/eval/ground_truth.json"))["invoices"]}
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))


q = lambda sql, *a: con.execute(sql, a).fetchall()

n = q("SELECT COUNT(*) FROM invoices")[0][0]
check("50 invoices loaded", n == 50, f"found {n}")

bad = q("""SELECT i.invoice_id, i.subtotal_cents, SUM(l.amount_cents) FROM invoices i
           JOIN invoice_lines l USING(invoice_id) GROUP BY i.invoice_id
           HAVING i.subtotal_cents != SUM(l.amount_cents)""")
nolines = q("SELECT invoice_id FROM invoices WHERE invoice_id NOT IN (SELECT invoice_id FROM invoice_lines)")
check("every invoice's lines sum to its printed subtotal", not bad and not nolines,
      f"{len(bad)} mismatches {bad[:5]}; {len(nolines)} without lines")
if bad:
    print("   (mismatches may be planted arithmetic errors; the printed subtotal is what the PDF says)")

tot = q("SELECT invoice_id, printed_total_cents, subtotal_cents, tax_cents FROM invoices")
check("printed total = subtotal + tax", all(t == s + x for _, t, s, x in tot),
      str([i for i, t, s, x in tot if t != s + x][:5]))

fn = dict(q("SELECT filename, printed_total_cents FROM invoices"))
diff = [(f, fn.get(f), g["printed_total_cents"]) for f, g in gt.items() if fn.get(f) != g["printed_total_cents"]]
check("parsed printed total == ground_truth printed_total_cents (50 invoices)",
      not diff and set(fn) == set(gt), f"{len(diff)} mismatches {diff[:5]}")

nc = q("SELECT COUNT(*) FROM documents WHERE kind='contract'")[0][0]
na = q("SELECT COUNT(*) FROM documents WHERE kind='amendment'")[0][0]
check("2 contracts + 4 amendments loaded", nc == 2 and na == 4 and q("SELECT COUNT(*) FROM amendments")[0][0] == 4,
      f"{nc} contracts, {na} amendments")

nr = q("SELECT COUNT(*) FROM rates")[0][0]
norc = q("SELECT COUNT(*) FROM rates WHERE source_page IS NULL OR source_page<1 OR source_doc IS NULL")[0][0]
beyond = q("""SELECT COUNT(*) FROM rates r JOIN documents d ON d.doc_id=r.source_doc WHERE r.source_page>d.page_count""")[0][0]
check("all rates have a valid source doc and page", nr > 0 and norc == 0 and beyond == 0, f"{nr} rates")

check("contract_id_hint empty on all invoices", q("SELECT COUNT(*) FROM invoices WHERE contract_id_hint IS NOT NULL")[0][0] == 0)
chunks = q("SELECT COUNT(*) FROM contract_chunks")[0][0]
hit = q("SELECT COUNT(*) FROM contract_chunks_fts WHERE contract_chunks_fts MATCH 'hosting'")[0][0]
check("contract chunks present and FTS5 index works", chunks > 0 and hit > 0, f"{chunks} chunks, 'hosting' hits {hit}")
pc = q("SELECT COUNT(*) FROM documents d WHERE page_count != (SELECT COUNT(*) FROM pages p WHERE p.doc_id=d.doc_id)")[0][0]
check("pages rows match page_count for every document", pc == 0)
nt = q("SELECT doc_id, page_no FROM pages WHERE TRIM(text)='' AND doc_id IN ('R','O')")
print(f"[INFO] contract pages with no text layer: {nt}")

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
