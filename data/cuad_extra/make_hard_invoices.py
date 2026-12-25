"""Harder versions of the same invoices: same IDs, facts and expected answers (expected.json).

Run: python make_hard_invoices.py   (needs reportlab, pypdf, Pillow, pdftoppm and tesseract)

Differences from invoices/: vendor wording, quantities itemised over several dated entries,
a layout and date style per supplier, facts moved to an activity statement, a paid previous
balance as a distraction, and every fourth invoice is an image-only "scan".
"""
import calendar
import random
import re
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from PIL import Image, ImageFilter
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from make_invoices import CONTRACTS, HERE, INVOICES, D, cents

OUT = HERE / "invoices_hard"

# How each supplier words a charge. None of this is the contract's wording.
ALIASES = [
    (r"Managed hosting fee", ["Server plan - monthly", "Web platform subscription"]),
    (r"Development support", ["Dev time (RT)", "Site changes / coding"]),
    (r"Bandwidth overage", ["Data transfer - excess", "Traffic above plan"]),
    (r"Annual maintenance", ["ForceField PSS software support, yr 1", "SW cover - year one"]),
    (r"Telephone support", ["Hotline assistance", "Remote assistance (phone)"]),
    (r"Equipment return", ["RMA handling", "Depot return processing"]),
    (r"On-site intervention, hours", ["Field engineer - at customer premises", "FE attendance, Kuwait"]),
    (r"on-site minimum", ["Call-out balance", "Field visit adjustment"]),
    (r"travel time", ["FE transit SJC-KWI", "Engineer en route"]),
    (r"ACH transaction", ["Bank debit processing", "eCheck items"]),
    (r"Wire transaction", ["Incoming wires", "Fedwire items"]),
    (r"AML check, US", ["Investor screening - domestic", "KYC/AML review (US)"]),
    (r"AML check, UK", ["Investor screening - UK", "KYC/AML review (GB)"]),
    (r"Reversal fees", ["Returned item charge", "ACH return handling"]),
    (r"Policy processing", ["EDP - in-force records", "Policy master file processing"]),
    (r"minimum monthly fee", ["Billing adjustment", "Monthly true-up"]),
    (r"Communication line", ["Data circuit + modem", "Line/port rental"]),
    (r"Visual stations", ["Terminals (CRT/PC)", "Workstation access"]),
    (r"Junior analyst", ["Programming - J. analyst", "Coding requests"]),
    (r"Senior analyst", ["Sr. systems analyst time", "Analysis - senior staff"]),
    (r"Bank drafts", ["PAC drafts run", "Draft items"]),
    (r"Education on-site", ["Training at your office", "Staff instruction, Austin"]),
    (r"Stock transfer administration", ["TA base fee", "Registrar & transfer agency - mo."]),
    (r"conversion", ["Records take-on", "Onboarding / system set-up"]),
    (r"DRS statements", ["Holder advices mailed", "DRS advice production"]),
    (r"Stock distribution", ["DRIP / distribution processing", "Shares issued on distribution"]),
    (r"Shareholder list", ["Holder list extract", "Register listing"]),
    (r"due diligence", ["Unclaimed property mailing", "Escheat outreach letters"]),
    (r"MPC Canton", ["CDZ>CNT movement", "Line haul Cadiz - Canton OH"]),
    (r"to Hammond", ["CDZ>HMD movement", "Line haul Cadiz - Hammond IN"]),
    (r"Loading detention", ["Waiting at shipper", "DTN - origin"]),
    (r"Unloading detention", ["Waiting at consignee", "DTN - destination"]),
    (r"Deadhead", ["Bobtail / empty repositioning", "DH mileage"]),
    (r"Spotting", ["Yard moves", "Tractor shunting"]),
    (r"Stainless steel pump", ["Pump (SS)", "Product pump usage"]),
    (r"layover, weekday, single", ["Held overnight - solo", "O/N hold (1 drv)"]),
    (r"layover, weekday, two", ["Held overnight - team", "O/N hold (2 drv)"]),
    (r"expedited", ["Team dispatch surcharge", "Hot-shot premium"]),
    (r"Monthly service fee", ["Note portfolio servicing", "Admin - outstanding notes"]),
    (r"monthly minimum", ["Servicing true-up", "Fee adjustment"]),
    (r"Investment kits", ["Prospectus packs sent", "Investor packets"]),
    (r"postcards", ["Direct mail pieces", "Promo card drop"]),
    (r"postcard project cap", ["Campaign credit", "Mailing allowance"]),
    (r"Platform user fee", ["Brokerage platform usage (USD mm)", "E-Path volume charge (mm)"]),
    (r"Technical support services", ["Tech desk retainer", "Platform care - monthly"]),
    (r"License and hosting", ["App platform - monthly", "Video service fee"]),
    (r"Implementation fee", ["API hook-up", "Integration set-up"]),
]


def describe(line, rng):
    """(vendor wording, fact for the activity statement or None)."""
    text = line["desc"]
    wording = next((rng.choice(w) for p, w in ALIASES if re.search(p, text, re.I)), None)
    if wording is None:
        raise SystemExit(f"no vendor wording for: {text}")
    fact = None
    if m := re.search(r"\((\d+) GB used\)", text):
        fact = f"Measured data transfer in period: {m[1]} GB"
    elif m := re.search(r"\((\d+) hours used", text):
        fact = f"Telephone log, total time this period: {m[1]} h"
    elif m := re.search(r"\((\d+) first-time users\)", text):
        where = "UK" if "UK" in text else "US"
        fact = f"New {where} investor accounts with a first transaction: {m[1]}"
    elif m := re.search(r"([\d.]+) h on site", text):
        what = "loading" if "Loading" in text else "unloading"
        fact = f"Driver record: {m[1]} h on site for {what}"
    elif m := re.search(r"Deadhead tractor, (\d+) miles", text):
        fact = f"Empty miles driven: {m[1]}"
    elif "Spotting" in text:
        fact = "Driver record: tractor used 2 h for spotting"
    elif m := re.search(r"\(([\d,]+) video views\)", text):
        fact = f"Video views recorded in period: {m[1]}"
    elif m := re.search(r"(\d+) accounts", text):
        fact = f"Holder accounts mailed: {m[1]}"
    return wording, fact


def work_dates(inv):
    if m := re.search(r"(\d{4}-\d\d-\d\d)", inv["service_period"]):
        return [date.fromisoformat(m[1])]
    y, m = map(int, inv["service_period"].split("-"))
    return [date(y, m, d) for d in range(1, calendar.monthrange(y, m)[1] + 1)]


def itemise(line, wording, days, rng):
    """Split a quantity into dated entries whose amounts add up to the billed amount exactly."""
    qty, rate = line["qty"], D(line["rate"])
    exact = cents(rate * qty) == cents(line["billed"]) and rate.as_tuple().exponent >= -2
    # A minimum, cap or month-end count applies to the whole charge, so these stay on one line.
    whole = re.search(r"On-site|postcards|Policy processing|Bandwidth", line["desc"])
    if whole or not (isinstance(qty, int) and qty >= 4 and len(days) > 1 and exact):
        return [(None, wording, qty, rate, line["billed"])]
    parts = min(qty, rng.randint(3, 6) if qty < 100 else rng.randint(8, 22))
    cuts = [0, *sorted(rng.sample(range(1, qty), parts - 1)), qty]
    sizes = [b - a for a, b in zip(cuts, cuts[1:])]
    when = sorted(rng.sample(days, parts))
    rows = [(d, wording, n, rate, rate * n) for d, n in zip(when, sizes)]
    assert sum(cents(r[4]) for r in rows) == cents(line["billed"])
    return rows


STYLES = [  # date format, page, title, column order, labels
    ("%d %B %Y", A4, "TAX INVOICE", "date desc qty rate amt", ("Inv. ref", "Date of issue", "Pay by", "Amount payable")),
    ("%d-%b-%y", letter, "STATEMENT OF CHARGES", "desc date qty rate amt", ("Bill no.", "Billed", "Due", "Balance due")),
    ("%b %d, %Y", letter, "Invoice", "qty desc rate amt date", ("Invoice #", "Date", "Payment due", "Total due")),
    ("%Y-%m-%d", A4, "SERVICE BILLING", "date desc amt qty rate", ("Document", "Raised", "Settle by", "NET TOTAL")),
]
HEADS = dict(date="Date", desc="Particulars", qty="Units", rate="@", amt="Amount")
WIDTHS = dict(date=75, desc=215, qty=55, rate=60, amt=80)


def build(inv, c, path, previous):
    rng = random.Random(inv["invoice_id"])
    n = int(c["id"][1:])
    fmt, page, title, order, labels = STYLES[n % len(STYLES)]
    font, bold = [("Helvetica", "Helvetica-Bold"), ("Times-Roman", "Times-Bold"), ("Courier", "Courier-Bold")][n % 3]
    days, rows, facts = work_dates(inv), [], []
    for line in inv["lines"]:
        wording, fact = describe(line, rng)
        rows += itemise(line, wording, days, rng)
        facts += [fact] if fact else []
    day = lambda s: date.fromisoformat(s).strftime(fmt)
    period = inv["service_period"]
    if "shipment" in period:
        ref, when = period.removeprefix("shipment ").split(", ")
        period = f"Pro/BOL {ref}, shipped {day(when)}"
    else:
        period = f"{day(days[0].isoformat())} to {day(days[-1].isoformat())}"

    w, h = page
    pdf = canvas.Canvas(str(path), pagesize=page, invariant=1)

    def footer(number):
        pdf.setFont(font, 7)
        pdf.drawString(40, 28, "SYNTHETIC - FOR SOFTWARE TESTING ONLY - NOT A REQUEST FOR PAYMENT")
        pdf.drawRightString(w - 40, 28, f"{inv['invoice_number']}  page {number}")

    pdf.setFont(bold, 15)
    pdf.drawString(40, h - 50, c["provider"])
    pdf.setFont(bold, 11)
    pdf.drawRightString(w - 40, h - 50, title)
    pdf.setFont(font, 9)
    y = h - 80
    for label, value in ((labels[0], inv["invoice_number"]), (labels[1], day(inv["invoice_date"])),
                         (labels[2], day(inv["due_date"])), ("Period", period),
                         ("Your PO", f"PO-{rng.randint(10000, 99999)}"), ("Currency", c["currency"])):
        pdf.drawRightString(w - 170, y, label + ":")
        pdf.drawString(w - 165, y, value)
        y -= 12
    pdf.drawString(40, h - 80, "Bill to:")
    pdf.drawString(40, h - 92, c["customer"])
    pdf.drawString(40, h - 104, "Attn: Accounts Payable")

    cols, x = [], 40
    for key in order.split():
        cols.append((key, x))
        x += WIDTHS[key]

    def cell(key, left, value):
        if key in ("qty", "rate", "amt"):
            pdf.drawRightString(left + WIDTHS[key] - 8, y, value)
        else:
            pdf.drawString(left, y, value)

    def header():
        nonlocal y
        pdf.setFont(bold, 9)
        for key, left in cols:
            cell(key, left, HEADS[key])
        pdf.line(40, y - 4, x, y - 4)
        pdf.setFont(font, 9)
        y -= 17

    y -= 20
    header()
    number = 1
    for when, wording, qty, rate, amount in rows:
        if y < 110:
            pdf.drawString(40, y, "continued...")
            footer(number)
            pdf.showPage()
            number, y = number + 1, h - 60
            header()
        values = dict(date=when.strftime(fmt) if when else "", desc=wording, qty=f"{qty:,}",
                      rate=f"{rate:,}", amt=f"{amount:,.2f}")
        for key, left in cols:
            cell(key, left, values[key])
        y -= 13
    pdf.line(40, y + 6, x, y + 6)
    y -= 12
    pdf.setFont(bold, 11)
    pdf.drawRightString(x - 8, y, f"{labels[3]}  {c['currency']} {inv['printed_total_cents'] / 100:,.2f}")
    footer(number)

    pdf.showPage()
    number, y = number + 1, h - 60
    pdf.setFont(bold, 11)
    pdf.drawString(40, y, "Activity statement and account notes")
    pdf.setFont(font, 9)
    notes = facts or ["No further activity detail for this period."]
    if previous:
        notes.append(f"Previous balance {c['currency']} {previous / 100:,.2f} - received with thanks, nothing to pay.")
    notes.append(rng.choice(["E&OE.", "Queries within 30 days, please.", "Please quote our reference on remittance."]))
    for text in notes:
        y -= 16
        pdf.drawString(40, y, text)
    footer(number)
    pdf.save()


def scan(path, seed):
    """Replace a PDF with a slightly skewed, noisy, image-only copy."""
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", "170", "-gray", "-png", str(path), f"{tmp}/p"], check=True)
        pages = []
        for png in sorted(Path(tmp).glob("p*.png")):
            img = Image.open(png).convert("L")
            noise = Image.frombytes("L", img.size, rng.randbytes(img.width * img.height))
            img = Image.blend(img, noise, 0.10).filter(ImageFilter.GaussianBlur(0.5))
            img = img.rotate(rng.uniform(-1.2, 1.2), expand=False, fillcolor=235, resample=Image.BICUBIC)
            jpg = png.with_suffix(".jpg")
            img.save(jpg, quality=60)
            pages.append((jpg, img.size))
        pdf = canvas.Canvas(str(path), invariant=1)
        for jpg, (pw, ph) in pages:
            size = (pw * 72 / 170, ph * 72 / 170)
            pdf.setPageSize(size)
            pdf.drawImage(ImageReader(str(jpg)), 0, 0, *size)
            pdf.showPage()
        pdf.save()


def read_text(path, scanned):
    if not scanned:
        return "\n".join(p.extract_text() for p in PdfReader(path).pages)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", "200", "-png", str(path), f"{tmp}/p"], check=True)
        return "\n".join(subprocess.run(["tesseract", str(p), "-", "--psm", "6"], check=True,
                                        capture_output=True, text=True).stdout
                         for p in sorted(Path(tmp).glob("p*.png")))


def main():
    OUT.mkdir(exist_ok=True)
    by_id = {c["id"]: c for c in CONTRACTS}
    previous, scans, long_ones, unreadable = {}, 0, 0, []
    for k, inv in enumerate(INVOICES):
        path = OUT / f"{inv['invoice_id']}.pdf"
        build(inv, by_id[inv["contract"]], path, previous.get(inv["contract"]))
        previous[inv["contract"]] = inv["printed_total_cents"]
        scanned = k % 4 == 3
        if scanned:
            scan(path, inv["invoice_id"])
            scans += 1
        long_ones += len(PdfReader(path).pages) > 2
        if f"{inv['printed_total_cents'] / 100:,.2f}" not in read_text(path, scanned):
            unreadable.append((inv["invoice_id"], "scan" if scanned else "text"))
    print(f"{len(INVOICES)} invoices, {scans} scanned, {long_ones} with more than one page of charges")
    print("total not readable:", unreadable or "none")


if __name__ == "__main__":
    main()
