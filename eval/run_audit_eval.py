"""Audit accuracy on data/cuad_extra: accuracy, precision, recall and F1.

Run: python eval/run_audit_eval.py C01 C02      (or: all)
     python eval/run_audit_eval.py --score      (only score what is already done; free)
Contracts and invoices are read and audited with the configured model, which costs money. Everything
goes to eval/audit_run/ (its own database, never db/app.sqlite). Finished audits are not repeated;
delete the folder to start again. Extracted rates are approved automatically, so the figures measure
the pipeline without a person's correction.

The positive class is "the invoice is wrong" (the auditor's verdict is incorrect).
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "cuad_extra"
OUT = ROOT / "eval" / "audit_run"


def money(text) -> Decimal | None:
    try:
        return Decimal(re.sub(r"[^\d.\-]", "", str(text)).strip("."))
    except InvalidOperation:
        return None


def overcharge_cents(report: dict) -> int | None:
    """Billed minus expected over the lines marked incorrect. None if the report does not say."""
    total = Decimal(0)
    for line in report["lines"]:
        if line["status"] == "incorrect":
            billed, expected = money(line["billed_amount"]), money(line["expected_amount"])
            if billed is None or expected is None:
                return None
            total += billed - expected
    return round(total * 100)


def ratio(n: int, d: int) -> float | None:
    return n / d if d else None


def confusion(pairs: list[tuple[bool, bool]]) -> dict:
    """pairs of (really wrong, flagged)."""
    tp, fp = sum(a and f for a, f in pairs), sum(f and not a for a, f in pairs)
    fn, tn = sum(a and not f for a, f in pairs), sum(not a and not f for a, f in pairs)
    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    f1 = None if precision is None or recall is None else ratio(2 * tp, 2 * tp + fp + fn)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": precision, "recall": recall, "f1": f1}


def score(invoices: list[dict], reports: dict) -> dict:
    """invoices from expected.json; reports: invoice_id -> audit report. Missing ones are not scored."""
    rows = []
    for i in invoices:
        report = reports.get(i["invoice_id"])
        if not report:
            continue
        wrong, verdict = i["overall"] == "fail", report["verdict"]
        rows.append({"invoice_id": i["invoice_id"], "wrong": wrong, "verdict": verdict,
                     # needs_review is never counted as right: the auditor did not decide
                     "right": verdict == ("incorrect" if wrong else "correct"),
                     "expected_cents": i["difference_cents"], "found_cents": overcharge_cents(report),
                     "failed_rules": i["failed_rules"], "summary": report["summary"]})
    caught = [r for r in rows if r["wrong"] and r["verdict"] == "incorrect"]
    return {
        "scored": len(rows), "total": len(invoices), "rows": rows,
        "accuracy": ratio(sum(r["right"] for r in rows), len(rows)),
        "needs_review": sum(r["verdict"] == "needs_review" for r in rows),
        "strict": confusion([(r["wrong"], r["verdict"] == "incorrect") for r in rows]),
        "with_review_as_flag": confusion([(r["wrong"], r["verdict"] != "correct") for r in rows]),
        "amount_right": sum(r["found_cents"] == r["expected_cents"] for r in caught), "caught": len(caught),
    }


def show(result: dict):
    pct = lambda v: "n/a" if v is None else f"{v:.0%}"
    print(f"\n{'invoice':9}  {'expected':9}  {'verdict':12}  {'overcharge':>10}  {'found':>10}  result")
    for r in result["rows"]:
        found = "?" if r["found_cents"] is None else f"{r['found_cents'] / 100:.2f}"
        print(f"{r['invoice_id']:9}  {'wrong' if r['wrong'] else 'right':9}  {r['verdict']:12}  "
              f"{r['expected_cents'] / 100:>10.2f}  {found:>10}  {'ok' if r['right'] else 'MISS'}")
    print(f"\nscored {result['scored']} of {result['total']} invoices; needs_review: {result['needs_review']}")
    print(f"accuracy  {pct(result['accuracy'])}")
    for name, key in (("flag = incorrect", "strict"), ("flag = incorrect or needs_review", "with_review_as_flag")):
        c = result[key]
        print(f"{name}: precision {pct(c['precision'])}, recall {pct(c['recall'])}, F1 {pct(c['f1'])} "
              f"(TP {c['tp']}, FP {c['fp']}, FN {c['fn']}, TN {c['tn']})")
    print(f"exact overcharge amount: {result['amount_right']} of {result['caught']} caught invoices")


def create_database(path: Path):
    """An empty database with the same tables as db/app.sqlite."""
    with closing(sqlite3.connect(f"file:{ROOT / 'db' / 'app.sqlite'}?mode=ro", uri=True)) as source:
        schema = source.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
    with closing(sqlite3.connect(path)) as con, con:
        for name, sql in schema:
            if not name.startswith("contract_chunks_fts_"):  # made by the virtual table itself
                con.execute(sql)


def load_reports() -> dict:
    return {p.stem: json.loads(p.read_text()) for p in (OUT / "reports").glob("*.json")}


def run(contracts: list[str], key: dict):
    """Read, load and audit. Imports are here so that SQLITE_PATH is already set."""
    from contract_checker.agents.config import load_settings
    from contract_checker.agents.llm import build_model
    from contract_checker.agents.run import audit
    from contract_checker.database import query
    from contract_checker.ingest import readers, store
    from contract_checker.ingest.graph import read_pdf
    from contract_checker.onboarding import store as proposals
    from contract_checker.onboarding.run import extract

    settings = load_settings()
    model = build_model(settings)
    print(f"model: {settings.provider} {settings.model_name}", flush=True)
    for cid in contracts:
        invoices = [i for i in key["invoices"] if i["contract"] == cid]
        try:
            if not query("SELECT 1 FROM documents WHERE doc_id=?", (cid,)):
                print(f"{cid}: reading the contract", flush=True)
                extract(cid, DATA / key["contracts"][cid]["file"], model, settings)
                proposals.approve(cid)
        except Exception as e:  # reported; the other contracts still run
            print(f"{cid}: FAILED to read the contract, {type(e).__name__}: {str(e)[:300]}", flush=True)
            continue
        numbers = {}  # invoice_id in the key -> number as loaded
        for i in invoices:  # load all of them first: audits look at earlier invoices
            name = Path(i["file"]).name
            try:
                found = query("SELECT invoice_id FROM invoices WHERE filename=?", (name,))
                if not found:
                    print(f"{cid}: reading {name}", flush=True)
                    pages = read_pdf(str(DATA / i["file"]))
                    data = readers.read_invoice(model, pages).model_dump()
                    store.add_invoice(data, cid, name, pages)
                    found = [{"invoice_id": data["number"]}]
                numbers[i["invoice_id"]] = found[0]["invoice_id"]
            except Exception as e:  # one unreadable invoice must not stop the others
                print(f"{name}: FAILED to load, {type(e).__name__}: {str(e)[:300]}", flush=True)
        for invoice_id, number in numbers.items():
            target = OUT / "reports" / f"{invoice_id}.json"
            if target.exists():
                continue
            usage = {}
            report = audit(number, model, settings, lambda *a, **k: None, usage=usage)
            if report["summary"].startswith("Audit failed"):  # not saved, so it runs again next time
                print(f"{invoice_id}: {report['summary'][:300]}", flush=True)
                continue
            target.write_text(json.dumps({**report, "usage": usage}, indent=1))
            print(f"{invoice_id}: {report['verdict']}", flush=True)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("contracts", nargs="*", help="contract ids such as C01, or all")
    parser.add_argument("--score", action="store_true")
    args = parser.parse_args(argv)
    key = json.loads((DATA / "expected.json").read_text())
    ids = list(key["contracts"]) if args.contracts == ["all"] else args.contracts
    if not args.score and (not ids or set(ids) - set(key["contracts"])):
        parser.error(f"name contracts from {list(key['contracts'])}, or all, or --score")
    (OUT / "reports").mkdir(parents=True, exist_ok=True)
    if not args.score:
        database = OUT / "eval.sqlite"
        os.environ.update(SQLITE_PATH=str(database), DB_BACKEND="sqlite",
                          TRACE_FILE=str(OUT / "trace.jsonl"), TRACE_STDERR="off")
        if not database.exists():
            create_database(database)
        run(ids, key)
    result = score(key["invoices"], load_reports())
    (OUT / "metrics.json").write_text(json.dumps(result, indent=1))
    show(result)
    return 0 if result["scored"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
