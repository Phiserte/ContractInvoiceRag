"""Real contracts + matching synthetic invoices.

Contracts (REAL, public SEC exhibits from the CUAD dataset, CC BY 4.0):
  R  Reynolds Consumer Products - Transition Services Agreement (52 pages)
  O  Oriental Financial Group / Metavante - Technology Outsourcing Agreement (47 pages)
Amendments (SYNTHETIC, clearly labelled) add the version-in-force problem the real documents leave open.
Invoices (SYNTHETIC) are computed from the real fee clauses; every planted error is asserted.
"""
import json
import os
import random
import re
import shutil
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import calendar
import io

from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

random.seed(20261222)
SRC = "/home/claude/real"
OUT = "/home/claude/contract_invoice_real"
W, H = A4
D = date.fromisoformat
norm = lambda s: re.sub(r"\s+", "", s).replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')


# ------------------------------------------------------------------ money and words
def usd(c):
    return f"{'-' if c < 0 else ''}${abs(c) // 100:,}.{abs(c) % 100:02d}"


def cents(x):
    return int((Decimal(str(x)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def num_words(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return ONES[n // 100] + " hundred" + (" " + num_words(n % 100) if n % 100 else "")
    if n < 1_000_000:
        return num_words(n // 1000) + " thousand" + (" " + num_words(n % 1000) if n % 1000 else "")
    return num_words(n // 1_000_000) + " million" + (" " + num_words(n % 1_000_000) if n % 1_000_000 else "")


def amount_words(c):
    d, cc = divmod(c, 100)
    return f"{num_words(d)} dollars and {cc:02d}/100".capitalize()


def month_bounds(period):
    y, m = map(int, period.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def last_weekday(y, m):
    d = date(y, m, calendar.monthrange(y, m)[1])
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def mlabel(period):
    s, _ = month_bounds(period)
    return s.strftime("%B %Y")


# ------------------------------------------------------------------ real PDFs: page finder
class Real:
    def __init__(self, file, key):
        self.file, self.key = file, key
        self.pages = [norm(p.extract_text() or "") for p in PdfReader(f"{SRC}/{file}").pages]
        self.doc = f"contracts/{file}"

    def ev(self, *parts, after=0):
        for i, t in enumerate(self.pages, 1):
            if i > after and all(norm(p) in t for p in parts):
                return dict(doc=self.doc, page=i, quotes=list(parts))
        raise SystemExit(f"quote not found together in {self.file}: {parts}")


# ------------------------------------------------------------------ invoice renderer (layout like the sample)
def draw_invoice(c, spec, total_pages):
    """Draws one invoice; returns (pages_used, ev_rows, ev_head)."""
    ev_rows, ev_head = [], {}
    LX, RX = (40, 330) if spec.get("layout", "A") == "A" else (330, 40)
    page = 1

    def footer():
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(40, 30, f"SYNTHETIC DOCUMENT - FOR SOFTWARE TESTING ONLY - {spec['file_label']} - "
                             f"Page {page} of {total_pages}")

    def head_first():
        c.setFont("Helvetica-Bold", 22)
        c.drawString(RX, H - 55, spec["title"])
        y = H - 82
        c.setFont("Helvetica", 9.5)
        for key, text in spec["info"]:
            c.drawString(RX, y, text)
            ev_head[key] = (1, text)
            y -= 14
        # seller
        y = H - 100
        c.setFont("Helvetica-Bold", 10.5)
        c.drawString(LX, y, spec["seller"][0])
        c.setFont("Helvetica", 9.5)
        for ln in spec["seller"][1:]:
            y -= 13
            c.drawString(LX, y, ln)
        y -= 28
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(LX, y, "Bill to:")
        c.setFont("Helvetica", 9.5)
        c.drawString(LX, y - 13, spec["buyer"][0])
        for ln in spec["buyer"][1:]:
            y -= 13
            c.drawString(LX, y - 13, ln)
        # basis lines
        y = H - 82 - 14 * len(spec["info"]) - 12
        c.setFont("Helvetica-Bold", 9)
        for k, text in spec["basis"]:
            c.drawString(RX, y, text)
            ev_head[k] = (1, text)
            y -= 13

    def table_head(y):
        c.setFont("Helvetica-Bold", 8.5)
        c.rect(40, y - 4, 515, 15)
        c.drawString(44, y, "CODE")
        c.drawString(104, y, "DESCRIPTION")
        c.drawRightString(395, y, "QTY")
        c.drawRightString(465, y, "UNIT PRICE")
        c.drawRightString(552, y, "AMOUNT")
        return y - 18

    head_first()
    y = table_head(H - 292)
    for row in spec["rows"]:
        need = 13 + (11 if row.get("sub") else 0)
        if y - need < 62:
            footer()
            c.showPage()
            page += 1
            c.setFont("Helvetica-Bold", 11)
            c.drawString(40, H - 50, f"{spec['title']} {spec['number']} (continued)")
            y = table_head(H - 80)
        c.setFont("Helvetica", 8.5)
        cells = [row["code"], row["desc"], row["qty"], row["unit"], row["amount"]]
        assert len(row["desc"]) <= 56, row["desc"]
        c.drawString(44, y, row["code"])
        c.drawString(104, y, row["desc"])
        c.drawRightString(395, y, row["qty"])
        c.drawRightString(465, y, row["unit"])
        c.drawRightString(552, y, row["amount"])
        ev_rows.append(dict(page=page, text=" ".join(cells), key=row["key"]))
        y -= 13
        if row.get("sub"):
            c.setFont("Helvetica-Oblique", 8)
            c.drawString(104, y, row["sub"])
            ev_rows.append(dict(page=page, text=row["sub"], key=row["key"] + ":sub"))
            y -= 11
    # totals
    if y - 130 < 55:
        footer()
        c.showPage()
        page += 1
        y = H - 80
    y -= 12
    c.line(40, y + 6, 555, y + 6)
    c.setFont("Helvetica-Bold", 9.5)
    for k, text in spec["totals"]:
        c.drawString(330, y - 8, text)
        ev_head[k] = (page, text)
        y -= 15
    c.setFont("Helvetica", 9)
    wy = y + 15 * len(spec["totals"]) - 8
    c.drawString(40, wy, "Total in words:")
    for i, ln in enumerate(spec["words"]):
        c.drawString(40, wy - 12 * (i + 1), ln)
    by = y - 30
    for i, ln in enumerate(spec["remit"]):
        c.drawString(40, by - 12 * i, ln)
    c.setFont("Helvetica-Oblique", 9)
    c.drawString(40, by - 12 * len(spec["remit"]) - 12, "Thank you for your business.")
    footer()
    c.showPage()
    return page, ev_rows, ev_head


def render_invoice(path, spec):
    buf = io.BytesIO()
    c0 = canvas.Canvas(buf, pagesize=A4)
    n, _, _ = draw_invoice(c0, spec, 0)
    c0.save()
    c = canvas.Canvas(path, pagesize=A4)
    n2, ev_rows, ev_head = draw_invoice(c, spec, n)
    c.save()
    assert n == n2
    return n, ev_rows, ev_head


def wrap_words(c, width=58):
    import textwrap
    return textwrap.wrap(amount_words(c), width)


def write_text_pdf(path, pages, label):
    c = canvas.Canvas(path, pagesize=A4)
    for i, lines in enumerate(pages, 1):
        y = H - 60
        c.setFont("Helvetica-Bold", 11)
        c.drawString(50, y, lines[0])
        y -= 22
        c.setFont("Helvetica", 10)
        for ln in lines[1:]:
            assert len(ln) <= 92, ln
            assert y > 70
            c.drawString(50, y, ln)
            y -= 14.5
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(50, 35, f"SYNTHETIC AMENDMENT - FOR SOFTWARE TESTING ONLY - {label} - Page {i} of {len(pages)}")
        c.showPage()
    c.save()


# ------------------------------------------------------------------ setup dirs and real copies
for sub in ("contracts", "invoices"):
    os.makedirs(f"{OUT}/{sub}", exist_ok=True)
for f in ("Reynolds_TSA_real.pdf", "OFG_Metavante_real.pdf"):
    shutil.copy(f"{SRC}/{f}", f"{OUT}/contracts/{f}")
RY = Real("Reynolds_TSA_real.pdf", "R")
OF = Real("OFG_Metavante_real.pdf", "O")

# =================================================================== REYNOLDS
SERV = [  # code, short name, quote prefix in the real PDF, 2020 monthly fee (USD)
    ("G1.1.1", "Autosys job scheduling", "G1.1.1 Autosys", 10109),
    ("G1.1.2", "Citrix / virtual desktops", "G1.1.2 Citrix", 5834),
    ("G1.1.3", "Email, messaging and Teams", "G1.1.3 Collaboration", 32155),
    ("G1.1.4", "CRM (MS Dynamics)", "G1.1.4 CRM", 2014),
    ("G1.1.5", "Easy Software payments suite", "G1.1.5 Easy Software", 5073),
    ("G1.1.6", "EDI infrastructure", "G1.1.6 EDI Infrastructure", 4094),
    ("G1.1.7", "HP Dazel print control", "G1.1.7 HP Dazel", 5918),
    ("G1.1.8", "Hyperion / HFM", "G1.1.8 Hyperion", 4028),
    ("G1.1.9", "JDA planning and transport", "G1.1.9 JDA", 4815),
    ("G1.1.10", "RightFax", "G1.1.10 RightFax", 2292),
    ("G1.1.11", "RPA / Automation Anywhere", "G1.1.11 RPA", 11861),
    ("G1.1.12", "Sabrix tax engine", "G1.1.12 Sabrix", 7597),
    ("G1.1.13", "SharePoint", "G1.1.13 SharePoint", 9649),
    ("G1.1.14", "Maintenance Connect", "G1.1.14 Maintenance Connect", 4316),
    ("G1.2.1", "Site security applications", "G1.2.1 Site Security", 1583),
    ("G1.2.2", "Desktop and site management", "G1.2.2 Desktop & Site Management", 39079),
    ("G1.2.3", "IT security provisioning", "G1.2.3 IT Security Provisioning", 18479),
    ("G1.2.4", "IT procurement", "G1.2.4 IT Procurement", 9233),
    ("G1.2.5", "IT finance", "G1.2.5 IT Finance", 11113),
    ("G1.2.6", "Voice and cellular phone support", "G1.2.6 Voice and Cellular", 12137),
    ("G1.2.7", "Microsoft tenant management", "G1.2.7 Microsoft Tenant", 15637),
    ("G1.2.8", "AWS tenant management", "G1.2.8 AWS Tenant", 36835),
    ("G1.2.9", "LAN and WAN management", "G1.2.9 LAN & WAN", 97353),
    ("G1.2.10", "Governance", "G1.2.10 Governance", 41820),
    ("G1.2.11", "SAP Basis", "G1.2.11 SAP Basis", 61082),
    ("G1.2.12", "SQL management", "G1.2.12 SQL Management", 32720),
    ("G1.2.13", "Base infrastructure", "G1.2.13 Base Infrastructure", 220775),
]
SV = {s[0]: s for s in SERV}
F21 = {}
for code, name, q, fee in SERV:
    f = {"G1.2.8": 1.10, "G1.2.9": 1.00, "G1.2.13": 0.92}.get(code, 1.03)
    F21[code] = int(Decimal(fee * f).quantize(Decimal(1), rounding=ROUND_HALF_UP))
TERMINATED = {"G1.1.6": D("2021-07-01"), "G1.1.10": D("2021-07-01")}
AM1_EFF, AM2_EFF = D("2021-01-01"), D("2021-07-01")
HOURLY = [("PM", "G1.4.1", "Enhancements - Project Manager", 150, "Project Manager at $150 / hour"),
          ("SR", "G1.4.1", "Enhancements - Senior Engineer", 200, "Senior Engineer at $200 / hour"),
          ("JR", "G1.4.1", "Enhancements - Junior Engineer", 150, "Junior Engineer at $150 / hour"),
          ("CO", "G1.4.2", "IT Consulting Services", 200, "IT Consulting Services at $200 / hour")]
PASS = [("G1.3.1", "WAN services - site network vendor", "WAN Services", "ATT", (8000, 14000)),
        ("G1.3.2", "Voice and cellular usage costs", "Voice and Cellular", "VZW", (3000, 6500)),
        ("G1.3.3", "Multi-function device usage", "Multi-function device", "LEX", (1800, 3600))]
R_START, R_END = D("2020-02-04"), D("2022-02-03")


def fee_in_force(code, month_start):
    return (F21[code] if month_start >= AM1_EFF else SV[code][3]) * 100


def in_force(code, month_start):
    return not (code in TERMINATED and month_start >= TERMINATED[code])


# amendments (synthetic)
def build_reynolds_amendments():
    p1 = ["AMENDMENT NO. 1 TO TRANSITION SERVICES AGREEMENT - 2021 MONTHLY FEES", "",
          "This is a SYNTHETIC amendment written for software testing. It supplies the 2021 fees that",
          "Exhibit A of the real agreement leaves 'TBD'. Effective date: 2021-01-01.", "",
          "A1.1 With effect from 2021-01-01 the monthly fees for the services below are as follows.", ""]
    rows = {}
    for code, name, q, fee in SERV:
        line = f"{code} {name}: 2020 fee {usd(fee * 100)}, 2021 fee {usd(F21[code] * 100)}"
        p1.append(line)
        rows[code] = line
    p1 += ["", "A1.2 Hourly rates and all other terms of the Agreement are unchanged."]
    write_text_pdf(f"{OUT}/contracts/Reynolds_amendment_1_synthetic.pdf", [p1], "Reynolds amendment 1")
    t2 = "A2.1 With effect from 2021-07-01, services G1.1.6 and G1.1.10 are terminated."
    t3 = "A2.2 No fee accrues for G1.1.6 or G1.1.10 for any month beginning on or after 2021-07-01."
    p2 = ["AMENDMENT NO. 2 TO TRANSITION SERVICES AGREEMENT - SERVICE TERMINATION", "",
          "This is a SYNTHETIC amendment written for software testing. Effective date: 2021-07-01.", "", t2, "", t3, "",
          "A2.3 All other terms of the Agreement remain unchanged."]
    write_text_pdf(f"{OUT}/contracts/Reynolds_amendment_2_synthetic.pdf", [p2], "Reynolds amendment 2")
    return rows, [t2, t3]


AM1_ROWS, AM2_TEXT = build_reynolds_amendments()
AM1_DOC, AM2_DOC = "contracts/Reynolds_amendment_1_synthetic.pdf", "contracts/Reynolds_amendment_2_synthetic.pdf"

# hours plan: cumulative reaches EXACTLY 3,500 at the end of 2021-03
R_MONTHS = [f"2020-{m:02d}" for m in range(3, 13)] + [f"2021-{m:02d}" for m in range(1, 13)]
HOURS = {}
for p in R_MONTHS:
    HOURS[p] = {"PM": random.randint(30, 60), "SR": random.randint(80, 150), "JR": random.randint(50, 100),
                "CO": random.randint(25, 55)}
free_months = R_MONTHS[:R_MONTHS.index("2021-03") + 1]
diff = sum(sum(HOURS[p].values()) for p in free_months) - 3500
while diff != 0:
    p, role = random.choice(free_months), random.choice(["SR", "JR", "PM", "CO"])
    step = min(abs(diff), 9)
    if diff > 0 and HOURS[p][role] - step >= 15:
        HOURS[p][role] -= step
        diff -= step
    elif diff < 0:
        HOURS[p][role] += step
        diff += step
assert sum(sum(HOURS[p].values()) for p in free_months) == 3500

R_PLAN = [  # (period, label, planted rules, options, note)
    ("2020-03", "OK", set(), {}, ""),
    ("2020-04", "OK", set(), {}, ""),
    ("2020-05", "WRONG_FEE", {"F1"}, {"wrong_fee": ("G1.2.2", 39790)}, "G1.2.2 billed $39,790 instead of $39,079."),
    ("2020-06", "OK", set(), {}, ""),
    ("2020-07", "UNLISTED_SERVICE", {"F2"}, {"extra_service": ("G1.1.15", "Data warehouse hosting", 625000)},
     "G1.1.15 is not a service in Exhibit A."),
    ("2020-08", "FREE_HOURS_BILLED", {"F4"}, {"bill_free_hours": True},
     "Hours billed although the 3,500 free-hour allowance is not used up."),
    ("2020-09", "OK", set(), {}, ""),
    ("2020-10", "PASSTHROUGH_MARKUP", {"F6"}, {"markup": "G1.3.1"}, "WAN pass-through billed at 110% of the vendor cost."),
    ("2020-11", "ARITH_ERROR", {"F5"}, {"arith": ("G1.2.11", 50000)}, "Line amount is $500 more than qty x unit price."),
    ("2020-12", "OK_boundary_day_15", set(), {"days_after": 15}, "Edge case: invoice sent on day 15 after month end, which is allowed."),
    ("2021-01", "OLD_FEES_AFTER_AMENDMENT", {"F1"}, {"use_2020_fees": True}, "2020 fees billed for January 2021 (undercharge)."),
    ("2021-02", "OK", set(), {}, "2021 fees from Amendment 1."),
    ("2021-03", "OK_cumulative_exactly_3500", set(), {}, "Edge case: the free allowance is used up exactly this month."),
    ("2021-04", "OK_first_billable_month", set(), {}, "First month where labour hours are charged."),
    ("2021-05", "WRONG_HOURLY_RATE", {"F3"}, {"rate_override": ("SR", 225)}, "Senior Engineer billed at $225 instead of $200."),
    ("2021-06", "OK_service_ends_next_month", set(), {}, "Edge case: G1.1.6 and G1.1.10 are still billable in June."),
    ("2021-07", "TERMINATED_SERVICE_BILLED", {"F2"}, {"keep_terminated": True}, "EDI and RightFax billed after Amendment 2."),
    ("2021-08", "OK", set(), {}, ""),
    ("DUP:2021-08", "DUPLICATE_MONTH", {"F10"}, {"dup_days": 36}, "Second invoice for the same service month."),
    ("2021-09", "LATE_INVOICE", {"F8"}, {"days_after": 22}, "Invoice sent 22 days after month end (limit 15)."),
    ("2021-10", "DUE_DATE_TOO_EARLY", {"F9"}, {"due_days": 10}, "Due date is 10 days after the invoice, earlier than the contract allows."),
    ("2021-11", "OK", set(), {}, ""),
    ("2021-12", "OK", set(), {}, ""),
    ("2022-03", "OUTSIDE_TERM", {"F7"}, {"no_hours": True}, "Service month is after the 24-month term ended on 2022-02-03."),
]
R_NAMES = {"F1": "Monthly fee matches the fee in force", "F2": "Only services in Exhibit A and not terminated",
           "F3": "Hourly rate matches the contract rate", "F4": "First 3,500 labour hours are free",
           "F5": "Arithmetic is correct", "F6": "Pass-through billed at actual third-party cost",
           "F7": "Service month is inside the 24-month term", "F8": "Invoice sent within 15 days after month end",
           "F9": "Due date not earlier than the last business day of the month received",
           "F10": "Service month not invoiced twice"}


def r_contract_evidence(rule, month_start, rows_involved):
    ev = []
    if rule in ("F1", "F2"):
        for code in rows_involved:
            if code in SV:
                _, name, q, fee = SV[code]
                ev.append(RY.ev(q, f"${fee:,}"))
                if month_start >= AM1_EFF:
                    ev.append(dict(doc=AM1_DOC, page=1, quotes=[AM1_ROWS[code]]))
                if code in TERMINATED and month_start >= TERMINATED[code]:
                    ev.append(dict(doc=AM2_DOC, page=1, quotes=[AM2_TEXT[0]]))
        if rule == "F2":
            ev.append(RY.ev("the services described on Exhibit A hereto"))
    elif rule == "F3":
        ev += [RY.ev(h[4]) for h in HOURLY]
    elif rule == "F4":
        ev.append(RY.ev("RGHI shall provide the first 3,500 hours of internal labor pursuant to G1.4.1, G1.4.2, G1.4.3, and G1.4.4 at no charge"))
    elif rule == "F6":
        ev.append(RY.ev("G1.3.1 WAN Services", "pass-through of actual third-party costs"))
    elif rule == "F7":
        ev += [RY.ev("Effective February 4, 2020"), RY.ev("24 months from the Commencement Date")]
    elif rule == "F8":
        ev.append(RY.ev("within 15 days after the end of each month"))
    elif rule == "F9":
        ev.append(RY.ev("no later than the last business day of the month Recipient received such invoice"))
    elif rule == "F10":
        ev.append(RY.ev("an invoice setting forth the Fees for the Services provided to Recipient during such month"))
    return ev


def build_reynolds():
    out, hist = [], {"months": set(), "cum": 0, "cum_by_month": {}}
    seq = 0
    cum = 0
    firsts = {}
    for period, label, planted, opt, note in R_PLAN:
        seq += 1
        dup = period.startswith("DUP:")
        base_period = period.split(":")[1] if dup else period
        ms, me = month_bounds(base_period)
        # history for hours
        hrs = HOURS.get(base_period, {"PM": 40, "SR": 100, "JR": 60, "CO": 30})
        if opt.get("no_hours"):
            hrs = {"PM": 0, "SR": 0, "JR": 0, "CO": 0}
        tot = sum(hrs.values())
        cum_before = firsts[base_period] if dup else cum
        billable_total = max(0, min(tot, cum_before + tot - 3500))
        assert billable_total in (0, tot), "crossing month would be ambiguous"
        cum_after = cum_before + tot
        if not dup:
            firsts[base_period] = cum_before
            cum = cum_after
        # rows
        rows = []

        def add(code, desc, qty, unit, amount, key, sub=None, qtys=None):
            rows.append(dict(code=code, desc=desc, qty=qtys if qtys is not None else str(qty), unit=usd(unit),
                             amount=usd(amount), key=key, sub=sub, _qty=qty, _unit=unit, _amount=amount))
        for code, name, q, fee in SERV:
            billing_active = in_force(code, ms) or opt.get("keep_terminated")
            if not billing_active:
                continue
            unit = fee_in_force(code, ms)
            if opt.get("use_2020_fees"):
                unit = fee * 100
            if opt.get("wrong_fee") and opt["wrong_fee"][0] == code:
                unit = opt["wrong_fee"][1] * 100
            amount = unit
            if opt.get("arith") and opt["arith"][0] == code:
                amount += opt["arith"][1]
            add(code, name, 1, unit, amount, code)
        if opt.get("extra_service"):
            code, name, unit = opt["extra_service"]
            add(code, name, 1, unit, unit, code)
        for role, code, desc, rate, q in HOURLY:
            h = hrs[role]
            if h == 0:
                continue
            free = billable_total == 0 and not opt.get("bill_free_hours")
            unit = 0 if free else rate * 100
            if opt.get("rate_override") and opt["rate_override"][0] == role:
                unit = opt["rate_override"][1] * 100
            dsc = desc + (" (free allowance)" if free else "")
            add(code, dsc, h, unit, h * unit, f"H:{role}", qtys=f"{h:,}")
        passthru = {}
        for code, desc, vname, pre, (lo, hi) in PASS:
            cost = random.randint(lo * 100, hi * 100)
            billed = cost * 110 // 100 if opt.get("markup") == code else cost
            passthru[code] = cost
            add(code, desc, 1, billed, billed, code, sub=f"Third-party invoice {pre}-{base_period}: {usd(cost)} (at cost)")
        subtotal = sum(r["_amount"] for r in rows)
        inv_date = me + timedelta(days=opt.get("days_after", random.randint(4, 12)))
        if dup:
            inv_date = D("2021-09-12")
        due = (inv_date + timedelta(days=opt["due_days"])) if opt.get("due_days") else last_weekday(inv_date.year, inv_date.month)
        number = f"RGHI-TSA-{base_period}" + ("-B" if dup else "")
        title = "INVOICE"
        ref = "Transition Services Agreement, Exhibit A"
        info = [("number", f"Invoice No: {number}"), ("date", f"Invoice date: {inv_date}"), ("due", f"Due date: {due}"),
                ("ref", f"Agreement: {ref}"), ("period", f"Service month: {mlabel(base_period)}")]
        basis = [("cum", f"Internal labour hours to date (G1.4.x): {cum_after:,} (3,500 free)")]
        totals = [("subtotal", f"Subtotal: {usd(subtotal)}"), ("tax", "Sales and services tax (Section 5.5): $0.00"),
                  ("total", f"TOTAL DUE: {usd(subtotal)}")]
        spec = dict(title=title, number=number, info=info, basis=basis,
                    seller=["Reynolds Group Holdings Inc. (RGHI)", "Billing department (synthetic address)", "100 Example Parkway, Lincolnshire, IL"],
                    buyer=["Reynolds Consumer Products Inc. (RCP)", "Accounts payable (synthetic address)"],
                    rows=rows, totals=totals, words=wrap_words(subtotal),
                    remit=["Remit to: Example Bank NA (synthetic)", "Account: ****0000   Routing: 000000000"],
                    layout="A" if seq % 2 else "B", file_label=f"R_INV{seq:02d}")
        iid = f"R_INV{seq:02d}"
        n, ev_rows, ev_head = render_invoice(f"{OUT}/invoices/{iid}.pdf", spec)
        inv = dict(id=iid, seq=seq, period=base_period, ms=ms, me=me, date=inv_date, due=due, number=number, rows=rows,
                   subtotal=subtotal, total=subtotal, cum_before=cum_before, cum_after=cum_after, tot_hours=tot,
                   billable_total=billable_total, passthru=passthru, dup=dup)
        inv.update(spec=spec, ev_rows=ev_rows, ev_head=ev_head, label=label, planted=planted, note=note)
        out.append(inv)
    return out


def r_eval(inv, seen_months):
    ms, me = inv["ms"], inv["me"]
    rows = inv["rows"]
    R = {}
    # F1 / F2
    bad1, bad2 = [], []
    for r in rows:
        code = r["code"]
        if r["key"] in SV and code in SV:
            if not in_force(code, ms):
                bad2.append(code)
            elif r["_unit"] != fee_in_force(code, ms):
                bad1.append(code)
        elif r["key"] == code and code not in SV and not code.startswith("G1.3"):
            bad2.append(code)
    fixed = [r["code"] for r in rows if r["code"] in SV]
    R["F1"] = ("fail" if bad1 else "pass",
               "; ".join(f"{c} billed {usd([x for x in rows if x['code'] == c][0]['_unit'])}, fee in force {usd(fee_in_force(c, ms))}" for c in bad1)
               or "All monthly fees match the fee in force", bad1 or fixed)
    R["F2"] = ("fail" if bad2 else "pass",
               "; ".join(f"{c} is not a billable service on {ms}" for c in bad2) or "All billed services are listed and active", bad2 or fixed)
    # F3
    rates = {f"H:{h[0]}": h[3] * 100 for h in HOURLY}
    bad3 = [r for r in rows if r["key"] in rates and r["_unit"] > 0 and r["_unit"] != rates[r["key"]]]
    R["F3"] = ("fail" if bad3 else "pass",
               "; ".join(f"{r['desc']} billed {r['unit']} but contract rate is {usd(rates[r['key']])}" for r in bad3) or "Hourly rates match", [])
    # F4
    billed_h = sum(r["_qty"] for r in rows if r["key"] in rates and r["_unit"] > 0)
    exp_h = inv["billable_total"]
    ok4 = billed_h == exp_h
    R["F4"] = ("pass" if ok4 else "fail",
               f"Cumulative hours before this month {inv['cum_before']:,}; expected billable hours {exp_h}; billed {billed_h}", [])
    # F5
    bad5 = [r for r in rows if r["_amount"] != r["_qty"] * r["_unit"]]
    arith = [f"{r['code']} amount {r['amount']} but qty x unit = {usd(r['_qty'] * r['_unit'])}" for r in bad5]
    if inv["subtotal"] != sum(r["_amount"] for r in rows):
        arith.append("subtotal mismatch")
    R["F5"] = ("fail" if arith else "pass", "; ".join(arith) or "All arithmetic is correct", [])
    # F6
    bad6 = [r for r in rows if r["code"].startswith("G1.3") and r["_amount"] != inv["passthru"][r["code"]]]
    R["F6"] = ("fail" if bad6 else "pass",
               "; ".join(f"{r['code']} billed {r['amount']} but vendor cost is {usd(inv['passthru'][r['code']])}" for r in bad6)
               or "Pass-through billed at cost", [r["code"] for r in rows if r["code"].startswith("G1.3")])
    # F7
    inside = ms >= R_START and me <= R_END
    R["F7"] = ("pass" if inside else "fail", f"Service month {ms} to {me}; term {R_START} to {R_END}", [])
    # F8
    lim = me + timedelta(days=15)
    R["F8"] = ("pass" if inv["date"] <= lim else "fail", f"Invoice dated {inv['date']}; latest allowed {lim}", [])
    # F9
    j = inv["date"]
    exp_due = last_weekday(j.year, j.month)
    R["F9"] = ("pass" if inv["due"] >= exp_due else "fail", f"Due date {inv['due']}; not earlier than {exp_due}", [])
    # F10
    R["F10"] = ("fail" if inv["period"] in seen_months else "pass",
                f"Service month {inv['period']} {'already invoiced' if inv['period'] in seen_months else 'first invoice'}", [])
    # expected total
    if R["F7"][0] == "fail" or R["F10"][0] == "fail":
        exp = 0
        basis = "service outside term" if R["F7"][0] == "fail" else "month already invoiced"
    else:
        exp = 0
        for r in rows:
            if r["code"] in SV and in_force(r["code"], ms):
                exp += fee_in_force(r["code"], ms)
            elif r["key"] in rates:
                exp += (r["_qty"] * rates[r["key"]]) if exp_h > 0 else 0
            elif r["code"].startswith("G1.3"):
                exp += inv["passthru"][r["code"]]
        basis = "recomputed from the contract and amendments"
    return R, exp, basis


def r_invoice_evidence(inv, rule, involved):
    ev = []
    heads = inv["ev_head"]
    rows = {e["key"]: e for e in inv["ev_rows"]}

    def row(k):
        if k in rows:
            ev.append(dict(page=rows[k]["page"], text=rows[k]["text"]))
        if k + ":sub" in rows:
            ev.append(dict(page=rows[k + ":sub"]["page"], text=rows[k + ":sub"]["text"]))
    def head(k):
        pg, t = heads[k]
        ev.append(dict(page=pg, text=t))
    if rule in ("F1", "F2"):
        for k in involved:
            row(k)
        head("period")
    elif rule == "F3":
        for h in HOURLY:
            row(f"H:{h[0]}")
    elif rule == "F4":
        for h in HOURLY:
            row(f"H:{h[0]}")
        head("cum")
    elif rule == "F5":
        for r in inv["rows"]:
            row(r["key"])
        head("subtotal")
        head("total")
    elif rule == "F6":
        for k in involved:
            row(k)
    elif rule == "F7":
        head("period")
    elif rule in ("F8",):
        head("date")
        head("period")
    elif rule == "F9":
        head("date")
        head("due")
    elif rule == "F10":
        head("number")
        head("period")
    return ev


# =================================================================== OFG / METAVANTE
O_START, O_END = D("2007-11-05"), D("2014-11-30")
O_AM1_EFF, O_AM2_EFF = D("2008-10-01"), D("2009-04-01")
O_PERIODS = [f"2008-{m:02d}" for m in range(1, 13)] + [f"2009-{m:02d}" for m in range(1, 13)]
O_AM1 = "A1.1 From 2008-10-01, the user fee is $0.065 per card, per month."
O_AM2 = "A2.1 From 2009-04-01, the first 50,000 authentication attempts each month are free."
O_AM1_DOC, O_AM2_DOC = "contracts/OFG_amendment_1_synthetic.pdf", "contracts/OFG_amendment_2_synthetic.pdf"
write_text_pdf(f"{OUT}/{O_AM1_DOC}", [["AMENDMENT NO. 1 - MASTERCARD SECURECODE FEES", "",
                                        "This is a SYNTHETIC amendment written for software testing.", "", O_AM1, "",
                                        "A1.2 All other fees in Exhibit A remain unchanged."]], "OFG amendment 1")
write_text_pdf(f"{OUT}/{O_AM2_DOC}", [["AMENDMENT NO. 2 - AUTHENTICATION FEE ALLOWANCE", "",
                                        "This is a SYNTHETIC amendment written for software testing.", "", O_AM2, "",
                                        "A2.2 The fee of $0.01 per attempt applies to attempts above that number."]], "OFG amendment 2")
CARDS = {}
for i, p in enumerate(O_PERIODS):
    CARDS[p] = 49999 if i == 0 else 49999 + 440 * i + random.randint(-70, 70)
CARDS["2009-01"] = max(CARDS["2009-01"], 54000)
CARDS["2014-12"] = 71800
ATT = {p: random.randint(140000, 420000) for p in O_PERIODS}
ATT["2009-04"] = 380000
ATT["2009-09"] = 50000
ATT["2014-12"] = 433000
O_PLAN = [
    ("2008-01", "OK_first_month_with_one_time_fees", set(), {"one_time": True, "mc": True, "elect": False},
     "Edge case: 49,999 cards, so the MasterCard fee is $1,500; one-time fees are correct."),
    ("2008-02", "OK", set(), {}, ""),
    ("2008-03", "HOSTING_FEE_TWICE", {"O1"}, {"host_qty": 2}, "Hosting billed for two programs; contract says one charge."),
    ("2008-04", "OK", set(), {}, ""),
    ("2008-05", "AFTER_HOURS_NOT_ELECTED", {"O6"}, {"force_ah": True}, "After-hours support billed but not elected."),
    ("2008-06", "SETUP_FEE_AGAIN", {"O4"}, {"setup_again": True}, "One-time set-up fee billed a second time."),
    ("2008-07", "ARITH_ERROR", {"O7"}, {"arith": ("user", 1500)}, "User fee line is $15 more than qty x unit price."),
    ("2008-08", "OK_change_request", set(), {"cr_items": 2}, "Change request with two items: $275 + $55."),
    ("2008-09", "NEW_RATE_TOO_EARLY", {"O2"}, {"user_rate": "0.065"}, "Amendment 1 rate used before its effective date (undercharge)."),
    ("2008-10", "OK_new_rate", set(), {}, "First month at $0.065."),
    ("2008-11", "OLD_RATE_AFTER_AMENDMENT", {"O2"}, {"user_rate": "0.075"}, "Old user fee still billed after Amendment 1."),
    ("2008-12", "OK", set(), {}, ""),
    ("2009-01", "MASTERCARD_WRONG_TIER", {"O5"}, {"mc": True, "mc_amount": 150000}, "Over 50,000 cards, so the fee is $3,000, not $1,500."),
    ("2009-02", "OK", set(), {}, ""),
    ("DUP:2009-02", "DUPLICATE_MONTH", {"O10"}, {}, "Second invoice for the same service month."),
    ("2009-03", "OK", set(), {}, ""),
    ("2009-04", "OK_first_month_with_allowance", set(), {}, "First month with 50,000 free authentication attempts."),
    ("2009-05", "ALLOWANCE_NOT_APPLIED", {"O3"}, {"no_waiver": True}, "All attempts billed although the first 50,000 are free."),
    ("2009-06", "OK", set(), {}, ""),
    ("2009-07", "DUE_DATE_TOO_EARLY", {"O8"}, {"due_days": 15}, "Due in 15 days; the contract says 30 days after invoice date."),
    ("2009-08", "HTML_CONVERSION_WRONG_RATE", {"O4"}, {"html": (3, 75)}, "HTML conversion billed at $75 per document instead of $50."),
    ("2009-09", "OK_attempts_exactly_50000", set(), {}, "Edge case: exactly 50,000 attempts, so none are charged."),
    ("2009-10", "USER_FEE_ON_MORE_CARDS_THAN_REPORTED", {"O2"}, {"extra_cards": 1290}, "Billed cards exceed the cards in the activity report."),
    ("2009-11", "OK", set(), {}, ""),
    ("2009-12", "OK", set(), {}, ""),
    ("2014-12", "OUTSIDE_TERM", {"O9"}, {}, "Service month is after the agreement ended on 2014-11-30."),
]
O_NAMES = {"O1": "One hosting charge per month", "O2": "User fee rate and card count", "O3": "Authentication fee and free allowance",
           "O4": "One-time fees (set-up, HTML conversion, change requests)", "O5": "MasterCard annual fee tier (January only)",
           "O6": "After-hours support only if elected", "O7": "Arithmetic is correct", "O8": "Due date at least 30 days after invoice date",
           "O9": "Service month inside the agreement term", "O10": "Service month not invoiced twice"}


def o_user_rate(ms):
    return Decimal("0.065") if ms >= O_AM1_EFF else Decimal("0.075")


def o_waiver(ms):
    return 50000 if ms >= O_AM2_EFF else 0


def o_contract_evidence(rule, ms):
    ev = []
    if rule == "O1":
        ev.append(OF.ev("Monthly Web site Hosting Fee: $38 per month"))
    elif rule == "O2":
        ev.append(OF.ev("User fee: $0.075 per card, per month"))
        if ms >= O_AM1_EFF:
            ev.append(dict(doc=O_AM1_DOC, page=1, quotes=[O_AM1]))
    elif rule == "O3":
        ev.append(OF.ev("Authentication fee: $0.01 per SecureCode authentication attempt"))
        if ms >= O_AM2_EFF:
            ev.append(dict(doc=O_AM2_DOC, page=1, quotes=[O_AM2]))
    elif rule == "O4":
        ev += [OF.ev("Set-up fee: $800 per scheduled implementation"), OF.ev("HTML Conversion fee: $50 per document"),
               OF.ev("Change requests: $275 for each individual request", "$55 for each subsequent item")]
    elif rule == "O5":
        ev += [OF.ev("the fee is $1,500 per year for clients with fewer than 50,000 combined MasterCard credit and debit cards"),
               OF.ev("For clients with 50,000 or more cards, the fee is $3,000 per year")]
    elif rule == "O6":
        ev.append(OF.ev("Cardholder support pricing for after hours: $35 per month"))
    elif rule == "O8":
        ev.append(OF.ev("shall be due thirty (30) days following the date of invoice"))
    elif rule == "O9":
        ev.append(OF.ev("The term of this Agreement shall commence on the Effective Date and end on November 30, 2014"))
    elif rule == "O10":
        ev.append(OF.ev("Customer shall pay the Monthly Base Fee in advance on the first day"))
    return ev


def build_ofg():
    out, seq, firsts = [], 0, {}
    for period, label, planted, opt, note in O_PLAN:
        seq += 1
        dup = period.startswith("DUP:")
        base = period.split(":")[1] if dup else period
        ms, me = month_bounds(base)
        cards, att = CARDS[base], ATT[base]
        elected = base >= "2008-07" and base != "2014-12" or base == "2014-12"
        elected = base >= "2008-07"
        rows = []

        def add(code, desc, qty, unit, amount, key, qtys=None, sub=None):
            rows.append(dict(code=code, desc=desc, qty=qtys if qtys is not None else str(qty), unit=usd(unit),
                             amount=usd(amount), key=key, sub=sub, _qty=qty, _unit=unit, _amount=amount))
        add("SC-01", "Web site hosting fee (credit and debit)", opt.get("host_qty", 1), 3800, opt.get("host_qty", 1) * 3800, "host")
        rate = Decimal(opt.get("user_rate", str(o_user_rate(ms))))
        bq = cards + opt.get("extra_cards", 0)
        ucents = cents(rate)
        uamt = cents(Decimal(bq) * rate)
        if opt.get("arith") and opt["arith"][0] == "user":
            uamt += opt["arith"][1]
        add("SC-02", f"User fee per card per month at ${rate}", bq, ucents if False else cents(rate), uamt, "user",
            qtys=f"{bq:,}")
        # unit price needs three decimals: show as text
        rows[-1]["unit"] = f"${rate}"
        waiver = 0 if opt.get("no_waiver") else o_waiver(ms)
        bill_att = max(0, att - waiver)
        add("SC-03", "Authentication attempts (billable)", bill_att, 1, cents(Decimal(bill_att) * Decimal("0.01")), "auth",
            qtys=f"{bill_att:,}")
        rows[-1]["unit"] = "$0.01"
        if elected or opt.get("force_ah"):
            add("SC-04", "After-hours cardholder support (debit/prepaid)", 1, 3500, 3500, "ah")
        if opt.get("one_time"):
            add("SC-05", "Set-up fee (one implementation)", 1, 80000, 80000, "setup")
            add("SC-06", "HTML conversion fee per document", 2, 5000, 10000, "html", qtys="2")
            add("SC-07", "Change request - first item", 1, 27500, 27500, "cr1")
            add("SC-08", "Change request - each subsequent item", 2, 5500, 11000, "cr2", qtys="2")
        if opt.get("setup_again"):
            add("SC-05", "Set-up fee (one implementation)", 1, 80000, 80000, "setup")
        if opt.get("cr_items"):
            n = opt["cr_items"]
            add("SC-07", "Change request - first item", 1, 27500, 27500, "cr1")
            add("SC-08", "Change request - each subsequent item", n - 1, 5500, (n - 1) * 5500, "cr2")
        if opt.get("html"):
            q, u = opt["html"]
            add("SC-06", "HTML conversion fee per document", q, u * 100, q * u * 100, "html")
        if opt.get("mc"):
            amt = opt.get("mc_amount", 300000 if cards >= 50000 else 150000)
            add("SC-09", "MasterCard annual directory and program fee", 1, amt, amt, "mc")
        subtotal = sum(r["_amount"] for r in rows)
        inv_date = me + timedelta(days=random.randint(3, 10))
        if dup:
            inv_date = D("2009-03-12")
        due = inv_date + timedelta(days=opt.get("due_days", 30))
        number = f"MV-{base.replace('-', '')}-{'B' if dup else 'A'}"
        info = [("number", f"Invoice No: {number}"), ("date", f"Invoice date: {inv_date}"), ("due", f"Due date: {due}"),
                ("ref", "Agreement: Technology Outsourcing Agreement"), ("period", f"Service month: {mlabel(base)}")]
        basis = [("cards", f"Cards enrolled or active (activity report): {cards:,}"),
                 ("att", f"SecureCode authentication attempts: {att:,}"),
                 ("elect", f"After-hours support elected: {'Yes' if elected else 'No'}")]
        if opt.get("cr_items") or opt.get("one_time"):
            basis.append(("crn", f"Change request items submitted: {opt.get('cr_items', 3)}"))
        totals = [("subtotal", f"Subtotal: {usd(subtotal)}"), ("tax", "Taxes: not included (Section 5.3)"),
                  ("total", f"TOTAL DUE: {usd(subtotal)}")]
        spec = dict(title="INVOICE", number=number, info=info, basis=basis,
                    seller=["Metavante Corporation", "Customer billing (synthetic address)", "100 Example Drive, Milwaukee, WI"],
                    buyer=["Oriental Financial Group Inc.", "Accounts payable (synthetic address)"],
                    rows=rows, totals=totals, words=wrap_words(subtotal),
                    remit=["Remit to: Example Bank NA (synthetic)", "Account: ****0000   Routing: 000000000"],
                    layout="A" if seq % 2 else "B", file_label=f"O_INV{seq:02d}")
        iid = f"O_INV{seq:02d}"
        n, ev_rows, ev_head = render_invoice(f"{OUT}/invoices/{iid}.pdf", spec)
        out.append(dict(id=iid, seq=seq, period=base, ms=ms, me=me, date=inv_date, due=due, number=number, rows=rows,
                        subtotal=subtotal, total=subtotal, cards=cards, att=att, elected=elected, dup=dup, opt=opt,
                        first=(base == "2008-01" and not dup), spec=spec, ev_rows=ev_rows, ev_head=ev_head,
                        label=label, planted=planted, note=note))
    return out


def o_eval(inv, seen):
    ms = inv["ms"]
    rows = {r["key"]: r for r in inv["rows"]}
    R = {}
    host = rows["host"]
    R["O1"] = ("pass" if host["_qty"] == 1 and host["_unit"] == 3800 else "fail",
               f"Hosting billed {host['qty']} x {host['unit']}; contract: one $38 charge per month", ["host"])
    u = rows["user"]
    rate = o_user_rate(ms)
    ok2 = Decimal(u["unit"][1:]) == rate and u["_qty"] == inv["cards"]
    R["O2"] = ("pass" if ok2 else "fail",
               f"User fee ${u['unit'][1:]} x {u['qty']}; expected ${rate} x {inv['cards']:,}", ["user"])
    a = rows["auth"]
    exp_att = max(0, inv["att"] - o_waiver(ms))
    R["O3"] = ("pass" if a["_qty"] == exp_att and a["unit"] == "$0.01" else "fail",
               f"Billable attempts {a['qty']}; expected {exp_att:,} (attempts {inv['att']:,}, free allowance {o_waiver(ms):,})", ["auth"])
    bad4 = []
    if "setup" in rows and not inv["first"]:
        bad4.append("set-up fee billed again")
    if "setup" in rows and rows["setup"]["_unit"] != 80000:
        bad4.append("set-up fee amount")
    if "html" in rows and rows["html"]["_unit"] != 5000:
        bad4.append(f"HTML conversion billed {rows['html']['unit']} per document instead of $50.00")
    if "cr1" in rows and rows["cr1"]["_unit"] != 27500:
        bad4.append("change request first item")
    if "cr2" in rows and rows["cr2"]["_unit"] != 5500:
        bad4.append("change request subsequent item")
    R["O4"] = ("fail" if bad4 else "pass", "; ".join(bad4) or "One-time fees are correct", [k for k in ("setup", "html", "cr1", "cr2") if k in rows])
    if inv["ms"].month == 1:
        exp_mc = 300000 if inv["cards"] >= 50000 else 150000
        mc = rows.get("mc")
        ok5 = mc is not None and mc["_amount"] == exp_mc
        R["O5"] = ("pass" if ok5 else "fail", f"January fee: {inv['cards']:,} cards, expected {usd(exp_mc)}, billed {mc['amount'] if mc else 'none'}", ["mc"])
    else:
        R["O5"] = ("fail" if "mc" in rows else "pass", "MasterCard fee billed outside January" if "mc" in rows else "No annual fee this month", ["mc"])
    ah = rows.get("ah")
    R["O6"] = ("fail" if (ah and not inv["elected"]) else "pass",
               f"After-hours support elected: {inv['elected']}; billed: {bool(ah)}", ["ah"])
    arith = [f"{r['code']} amount {r['amount']} but qty x unit = {usd(cents(Decimal(r['_qty']) * Decimal(r['unit'][1:].replace(',', ''))))}"
             for r in inv["rows"] if r["_amount"] != cents(Decimal(r["_qty"]) * Decimal(r["unit"][1:].replace(",", "")))]
    if inv["subtotal"] != sum(r["_amount"] for r in inv["rows"]):
        arith.append("subtotal mismatch")
    R["O7"] = ("fail" if arith else "pass", "; ".join(arith) or "All arithmetic is correct", [])
    R["O8"] = ("pass" if inv["due"] >= inv["date"] + timedelta(days=30) else "fail",
               f"Invoice {inv['date']}, due {inv['due']}; not earlier than {inv['date'] + timedelta(days=30)}", [])
    inside = inv["ms"] >= O_START and inv["me"] <= O_END
    R["O9"] = ("pass" if inside else "fail", f"Service month {ms} to {inv['me']}; term {O_START} to {O_END}", [])
    R["O10"] = ("fail" if inv["period"] in seen else "pass", f"Service month {inv['period']} {'already invoiced' if inv['period'] in seen else 'first invoice'}", [])
    if R["O9"][0] == "fail" or R["O10"][0] == "fail":
        exp, basis = 0, "service outside term" if R["O9"][0] == "fail" else "month already invoiced"
    else:
        exp = 3800 if "host" in rows else 0
        exp += cents(Decimal(inv["cards"]) * rate) if "user" in rows else 0
        exp += cents(Decimal(exp_att) * Decimal("0.01")) if "auth" in rows else 0
        exp += 3500 if (ah and inv["elected"]) else 0
        if "setup" in rows and inv["first"]:
            exp += 80000
        if "html" in rows:
            exp += rows["html"]["_qty"] * 5000
        if "cr1" in rows:
            exp += 27500 + (rows["cr2"]["_qty"] * 5500 if "cr2" in rows else 0)
        if "mc" in rows and inv["ms"].month == 1:
            exp += 300000 if inv["cards"] >= 50000 else 150000
        basis = "recomputed from the contract and amendments"
    return R, exp, basis


def o_invoice_evidence(inv, rule, involved):
    ev = []
    rows = {e["key"]: e for e in inv["ev_rows"]}
    heads = inv["ev_head"]

    def row(k):
        if k in rows:
            ev.append(dict(page=rows[k]["page"], text=rows[k]["text"]))

    def head(k):
        if k in heads:
            ev.append(dict(page=heads[k][0], text=heads[k][1]))
    for k in involved:
        row(k)
    if rule == "O2":
        head("cards")
    elif rule == "O3":
        head("att")
    elif rule == "O4":
        head("crn")
    elif rule == "O5":
        head("cards")
    elif rule == "O6":
        head("elect")
    elif rule == "O7":
        for r in inv["rows"]:
            row(r["key"])
        head("subtotal")
        head("total")
    elif rule == "O8":
        head("date")
        head("due")
    elif rule in ("O9", "O10"):
        head("period")
        if rule == "O10":
            head("number")
    return ev


# =================================================================== assemble
gt = {"note": "Contracts are REAL (CUAD, CC BY 4.0); amendments and invoices are SYNTHETIC. Statuses: pass, fail.",
      "contracts": {}, "invoices": []}
R_DOC, O_DOC = RY.doc, OF.doc
gt["contracts"]["R"] = dict(name="Reynolds Consumer Products - Transition Services Agreement", real_pdf=R_DOC,
                            synthetic_amendments=[AM1_DOC, AM2_DOC], term=[str(R_START), str(R_END)], rules=R_NAMES)
gt["contracts"]["O"] = dict(name="Oriental Financial Group / Metavante - Technology Outsourcing Agreement (SecureCode fees)",
                            real_pdf=O_DOC, synthetic_amendments=[O_AM1_DOC, O_AM2_DOC], term=[str(O_START), str(O_END)],
                            rules=O_NAMES)


def finish(inv, R, exp, basis, kind):
    failed = sorted(k for k, v in R.items() if v[0] == "fail")
    assert set(failed) == inv["planted"], f"{inv['id']} {inv['label']}: planted {inv['planted']} got {failed}\n{R}"
    results = {}
    for k, (st, reason, involved) in R.items():
        if kind == "R":
            ie = r_invoice_evidence(inv, k, involved)
            ce = r_contract_evidence(k, inv["ms"], involved)
        else:
            ie = o_invoice_evidence(inv, k, involved)
            ce = o_contract_evidence(k, inv["ms"])
        results[k] = dict(status=st, reason=reason, invoice_evidence=ie, contract_evidence=ce)
    diff = inv["total"] - exp
    gt["invoices"].append(dict(
        invoice_id=inv["id"], file=f"invoices/{inv['id']}.pdf", contract=kind, invoice_number=inv["number"],
        invoice_date=str(inv["date"]), due_date=str(inv["due"]), service_month=inv["period"],
        printed_total_cents=inv["total"], expected_total_cents=exp, difference_cents=diff,
        direction="none" if diff == 0 else ("overcharge" if diff > 0 else "undercharge"), expected_basis=basis,
        overall="approve" if not failed else "dispute", failed_rules=failed, planted=inv["label"],
        notes=[inv["note"]] if inv["note"] else [], results=results))


seen = set()
for inv in build_reynolds():
    R, exp, basis = r_eval(inv, seen)
    finish(inv, R, exp, basis, "R")
    seen.add(inv["period"])
seen = set()
for inv in build_ofg():
    R, exp, basis = o_eval(inv, seen)
    finish(inv, R, exp, basis, "O")
    seen.add(inv["period"])

tables = dict(
    reynolds=dict(monthly_fees_usd={c: dict(fee_2020=SV[c][3], fee_2021=F21[c], terminated_from=str(TERMINATED.get(c)) if c in TERMINATED else None) for c in SV},
                  hourly_rates_usd={h[0]: h[3] for h in HOURLY}, free_labour_hours=3500, term=[str(R_START), str(R_END)]),
    ofg=dict(hosting_per_month_usd=38, user_fee_per_card=[dict(from_date="2007-11-05", rate="0.075"), dict(from_date=str(O_AM1_EFF), rate="0.065")],
             auth_fee_per_attempt="0.01", auth_free_allowance=[dict(from_date="2007-11-05", n=0), dict(from_date=str(O_AM2_EFF), n=50000)],
             after_hours_per_month_usd=35, setup_usd=800, html_per_doc_usd=50, change_request_usd=dict(first=275, subsequent=55),
             mastercard_annual_usd=dict(under_50000=1500, at_least_50000=3000), term=[str(O_START), str(O_END)]))
json.dump(tables, open(f"{OUT}/rate_tables.json", "w"), indent=2)
json.dump(gt, open(f"{OUT}/ground_truth.json", "w"), indent=2)
print("invoices:", len(gt["invoices"]))
for g in gt["invoices"]:
    print(g["invoice_id"], g["service_month"], g["planted"], g["failed_rules"], g["direction"], g["difference_cents"] / 100)
