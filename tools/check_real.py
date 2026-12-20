"""Verify the real-contract dataset.
- every contract quote must appear on the cited page of the cited PDF (real contract or synthetic amendment)
- every invoice evidence text must appear on the cited invoice page
- the printed total in each invoice PDF must equal ground truth
Usage: python3 check_real.py /path/to/contract_invoice_real"""
import json, re, sys
from pypdf import PdfReader

root = sys.argv[1]
gt = json.load(open(f"{root}/ground_truth.json"))
norm = lambda s: re.sub(r"\s+", "", s).replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
cache = {}
def pages(doc):
    if doc not in cache:
        cache[doc] = [norm(p.extract_text() or "") for p in PdfReader(f"{root}/{doc}").pages]
    return cache[doc]
checked, errors = 0, []
for inv in gt["invoices"]:
    ip = pages(inv["file"])
    for rule, r in inv["results"].items():
        for e in r["invoice_evidence"]:
            checked += 1
            if norm(e["text"]) not in ip[e["page"] - 1]:
                errors.append(f"{inv['invoice_id']} {rule}: invoice text not on page {e['page']}: {e['text'][:70]}")
        for ce in r["contract_evidence"]:
            for q in ce["quotes"]:
                checked += 1
                if norm(q) not in pages(ce["doc"])[ce["page"] - 1]:
                    errors.append(f"{inv['invoice_id']} {rule}: quote not on {ce['doc']} p{ce['page']}: {q[:70]}")
    m = re.search(r"TOTALDUE:\$([\d,]+)\.(\d\d)", " ".join(ip))
    if not m or int(m.group(1).replace(",", "")) * 100 + int(m.group(2)) != inv["printed_total_cents"]:
        errors.append(f"{inv['invoice_id']}: printed total differs from ground truth")
    if inv["printed_total_cents"] - inv["expected_total_cents"] != inv["difference_cents"]:
        errors.append(f"{inv['invoice_id']}: difference arithmetic")
print(f"checked {checked} evidence items over {len(gt['invoices'])} invoices; problems: {len(errors)}")
for e in errors[:25]:
    print(" -", e)
sys.exit(1 if errors else 0)
