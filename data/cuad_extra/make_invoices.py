"""Synthetic invoices and expected answers for the 10 contracts in contracts/.

Run: python make_invoices.py   (needs reportlab and pypdf)
Writes invoices/*.pdf and expected.json. Stops if a rule quote is not on its cited page,
or if a generated PDF total does not match the expected data.
"""
import calendar
import json
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
CONTRACTS, INVOICES = [], []


def D(x):
    return Decimal(str(x))


def cents(x):
    return int((D(x) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def contract(cid, provider, customer, currency, rules, notes=()):
    """rules: {id: (rule text, page, quote that must appear on that page)}"""
    rules = {**rules,
             "DUP": ("The same charge for the same period or shipment is not billed twice", None, None),
             "MATH": ("Quantity x rate equals each line amount, and lines add to the total", None, None)}
    CONTRACTS.append(dict(id=cid, provider=provider, customer=customer, currency=currency,
                          file=next((HERE / "contracts").glob(cid + "_*.pdf")).name,
                          rules=rules, notes=list(notes)))


def L(desc, qty, rate, ok=None, amount=None):
    """One invoice line. ok = the correct amount, if the billed one is wrong."""
    billed = D(amount) if amount is not None else D(qty) * D(rate)
    return dict(desc=desc, qty=qty, rate=rate, billed=billed, ok=billed if ok is None else D(ok))


def inv(period, invoiced, due, lines, fail=None, note="", void=False):
    """void: nothing on the invoice is payable (duplicate or outside the term)."""
    cid = CONTRACTS[-1]["id"]
    n = 1 + sum(i["contract"] == cid for i in INVOICES)
    printed = sum(cents(l["billed"]) for l in lines)
    expected = 0 if void else sum(cents(l["ok"]) for l in lines)
    INVOICES.append(dict(
        invoice_id=f"{cid}_INV{n:02}", file=f"invoices/{cid}_INV{n:02}.pdf", contract=cid,
        invoice_number=f"{cid}-{1000 + n * 7}", invoice_date=invoiced, due_date=due, service_period=period,
        printed_total_cents=printed, expected_total_cents=expected, difference_cents=printed - expected,
        overall="fail" if fail else "pass", failed_rules=[fail] if fail else [], notes=note, lines=lines))


def plus(day, days):
    return (date.fromisoformat(day) + timedelta(days)).isoformat()


def after(month, day=3, terms=30):
    """Invoice date in the month after the service month, and a due date."""
    y, m = map(int, month.split("-"))
    issued = date(y + m // 12, m % 12 + 1, day).isoformat()
    return issued, plus(issued, terms)


# ---------------------------------------------------------------- C01 managed hosting
contract("C01", "deep systems", "AstroNutrition.com", "CAD", {
    "H1": ("Hosting is 175 per month", 1, "Managed hosting fees are $175 per month"),
    "H2": ("10 GB included; 20 per GB beyond 10", 1, "overages at $20 for each 1 G beyond 10"),
    "H3": ("Development work is CAD 55 per hour", 1, "charged at a rate of $55 CAD per hour"),
    "H4": ("Term is 2005-03-01 to 2006-02-28", 1, "beginning March 1, 2005 and ending February 28, 2006"),
}, ["The hosting fee has no currency code in the contract; CAD is assumed, as for the hourly rate."])
host = L("Managed hosting fee", 1, 175)
dev = lambda h, rate=55, ok=None: L("Development support, hours", h, rate, ok)
bw = lambda used, qty=None, ok=None: L(f"Bandwidth overage ({used} GB used)", used - 10 if qty is None else qty, 20, ok)
inv("2005-03", *after("2005-03", 1), [host])
inv("2005-04", *after("2005-04", 1), [host, bw(13), dev(4)])
inv("2005-05", *after("2005-05", 1), [L("Managed hosting fee", 1, 195, 175)], "H1")
inv("2005-06", *after("2005-06", 1), [host, dev(6)])
inv("2005-07", *after("2005-07", 1), [host, bw(14, 14, 80)], "H2")
inv("2005-08", *after("2005-08", 1), [host, dev(8, 65, 440)], "H3")
inv("2005-09", *after("2005-09", 1), [host, dev(3)], note="Bandwidth not billed: at or under 10 GB.")
inv("2005-04", *after("2005-07", 9), [host, bw(13), dev(4)], "DUP", "Repeats INV02.", void=True)
inv("2006-03", *after("2006-03", 1), [host], "H4", void=True)

# ---------------------------------------------------------------- C02 software maintenance
contract("C02", "XImage Corporation", "SAGEM S.A., MORPHO Systemes", "USD", {
    "M1": ("Annual maintenance charge is 24,502 for the first year", 3, "US $24502 for the first"),
    "M2": ("First 40 telephone hours per one-year term are free, then 100 per hour", 2, "in excess of 40 hours"),
    "M3": ("On-site is 125 per hour, minimum 2,000 per intervention", 4, "minimum total charge of"),
    "M4": ("Travel time is not charged", 4, "will not charge for travel time"),
    "M5": ("Returned equipment: 100 per shipment", 4, "administration fee of $100 per shipment"),
    "M6": ("Due date at least 30 days after the invoice", 3, "within thirty (30) days"),
}, ["First term: 1993-12-10 to 1994-12-09. Telephone hours accumulate across invoices in date order."])
phone = lambda used, qty, ok=None: L(f"Telephone support, billable hours ({used} hours used this period)", qty, 100, ok)
ship = lambda n=1, rate=100, ok=None: L("Equipment return administration, shipments", n, rate, ok)
onsite = lambda h: L("On-site intervention, hours", h, 125)
inv("1993-12", "1993-12-10", "1994-01-14", [L("Annual maintenance charge, year 1", 1, 24502)])
inv("1994-02", *after("1994-02"), [phone(25, 25, 0), ship()], "M2", "25 hours used so far, all free.")
inv("1994-03", *after("1994-03"), [phone(22, 7)], note="47 hours used so far; 7 over the 40 free.")
inv("1994-04", *after("1994-04"), [onsite(10), L("Adjustment to on-site minimum charge", 1, 750)])
inv("1994-05", *after("1994-05"), [onsite(20), L("Engineer travel time, hours", 14, 125, 0)], "M4")
inv("1994-06", *after("1994-06"), [phone(6, 6), ship()])
inv("1994-07", *after("1994-07"), [L("Annual maintenance charge, year 1", 1, 24502, 0)], "M1", "Already billed on INV01.")
inv("1994-08", *after("1994-08", 3, 10), [phone(5, 5)], "M6")
inv("1994-09", *after("1994-09"), [ship(2, 150, 200)], "M5")

# ---------------------------------------------------------------- C03 crowdfunding services
contract("C03", "StartEngine Crowdfunding, Inc.", "Solutions Vending International, Inc", "USD", {
    "S1": ("ACH transaction fee is 1", 1, "ACH transaction: $1"),
    "S2": ("Wire fee is 15", 1, "Wire: $15"),
    "S3": ("AML is 2 (UK 5) per user, on the first transaction only", 1, "per User per initial transaction"),
    "S4": ("Reversal fee is 7", 2, "additional $7 reversal fee"),
}, ["Effective date taken from the signature date, 2019-08-19."])
ach = lambda n, rate=1, ok=None: L("ACH transaction fees", n, rate, ok)
wire = lambda n, rate=15, ok=None: L("Wire transaction fees", n, rate, ok)
aml = lambda n, first=None, ok=None: L(f"AML check, US ({n if first is None else first} first-time users)", n, 2, ok)
uk = lambda n: L(f"AML check, UK ({n} first-time users)", n, 5)
rev = lambda n, rate=7, ok=None: L("Reversal fees", n, rate, ok)
inv("2019-09", *after("2019-09"), [ach(340), wire(12), aml(61), uk(4)])
inv("2019-10", *after("2019-10"), [ach(520), wire(20), aml(88), rev(3)])
inv("2019-11", *after("2019-11"), [ach(410, "1.50", 410), aml(52)], "S1")
inv("2019-12", *after("2019-12"), [ach(290), wire(18, 25, 270)], "S2")
inv("2020-01", *after("2020-01"), [ach(375), wire(9), uk(6)])
inv("2020-02", *after("2020-02"), [ach(300), aml(130, 47, 94)], "S3")
inv("2020-03", *after("2020-03"), [ach(265), rev(5, 15, 35)], "S4")
inv("2019-10", *after("2019-12", 15), [ach(520), wire(20), aml(88), rev(3)], "DUP", "Repeats INV02.", void=True)

# ---------------------------------------------------------------- C04 data processing outsourcing
contract("C04", "Virtual Item Processing Systems, Inc.", "Brokers National Life Assurance Company", "USD", {
    "B1": ("Processing is 0.305 per policy per month", 17, "Fee = $.305/per policy per month"),
    "B2": ("Minimum monthly fee is 5,000", 4, "five thousand dollars ($5,000) per month"),
    "B3": ("Line 200, visual station 25, printers 25 or 150 per month", 5, "each communication line and adapter $200"),
    "B4": ("Hourly: senior analyst 100, junior 85, education on-site 90", 16, "EDUCATION: ON-S"),
    "B5": ("Bank draft processing is 0.06 per draft", 16, "BANK DRAFT PROCESSING"),
    "B6": ("Due date at least 10 days after the invoice", 5, "within ten (10) days"),
}, ["Effective 2006-05-01. The 5,000 minimum is applied to the per-policy processing fee."])
pol = lambda n, rate="0.305", ok=None: L("Policy processing fee, policies", n, rate, ok)
minadj = lambda amt, ok=None: L("Adjustment to minimum monthly fee", 1, amt, ok)
line = L("Communication line and adapter", 1, 200)
vs = lambda n, rate=25, ok=None: L("Visual stations", n, rate, ok)
junior = lambda h, rate=85, ok=None: L("Junior analyst programming, hours", h, rate, ok)
arrears = lambda m, terms=15: after(m, 2, terms)
inv("2006-06", *arrears("2006-06"), [pol(21400), line, vs(6)])
inv("2006-07", *arrears("2006-07"), [pol(12000), minadj(1340), junior(10)])
inv("2006-08", *arrears("2006-08"), [pol(20500, "0.35", "6252.50"), line], "B1")
inv("2006-09", *arrears("2006-09"), [pol(19000), minadj(1200, 0)], "B2", "Processing fee already exceeds 5,000.")
inv("2006-10", *arrears("2006-10"), [pol(22100), L("Bank drafts processed", 8400, "0.06"),
                                     L("Senior analyst, hours", 6, 100)])
inv("2006-11", *arrears("2006-11"), [pol(21800), junior(12, 100, 1020)], "B4")
inv("2006-12", *arrears("2006-12"), [pol(21900), vs(8, 40, 200)], "B3")
inv("2007-01", *arrears("2007-01", 5), [pol(22300), line], "B6")
inv("2006-06", *after("2006-08", 20, 15), [pol(21400), line, vs(6)], "DUP", "Repeats INV01.", void=True)
inv("2007-02", *arrears("2007-02"), [pol(22450), L("Education on-site, hours", 8, 90)])

# ---------------------------------------------------------------- C05 transfer agent
contract("C05", "BNY Mellon Shareowner Services", "Blackstone / GSO Long-Short Credit Income Fund", "USD", {
    "T1": ("Administration is 18,000 a year, billed monthly (1,500)", 14, "Annual Fee, payable monthly"),
    "T2": ("Conversion fee of 2,500 is one-time", 14, "one-time"),
    "T3": ("Stated unit fees and 500 minimums apply", 15, "Lists, per name listed $0.05"),
    "T4": ("Due date at least 30 days after the invoice", 8, "within thirty (30) days of the invoice date"),
}, ["Dated 2011-01-26."])
adm = L("Stock transfer administration, monthly", 1, 1500)
conv = lambda ok=None: L("Full fast closing / conversion (one-time)", 1, 2500, ok)
inv("2011-02", *after("2011-02"), [adm, conv()])
inv("2011-03", *after("2011-03"), [adm, L("DRS statements and advices", 640, "0.25")])
inv("2011-04", *after("2011-04"), [L("Stock transfer administration, monthly", 1, 1800, 1500)], "T1")
inv("2011-05", *after("2011-05"), [adm, conv(0)], "T2", "Conversion already billed on INV01.")
inv("2011-06", *after("2011-06"), [adm, L("Stock distribution events, shares", 900, "3.50")])
inv("2011-07", *after("2011-07"), [adm, L("Shareholder list, names", 14000, "0.07", 700)], "T3")
inv("2011-08", *after("2011-08", 3, 10), [adm], "T4")
inv("2011-03", *after("2011-05", 20), [adm, L("DRS statements and advices", 640, "0.25")], "DUP",
    "Repeats INV02.", void=True)
inv("2011-09", *after("2011-09"), [adm, L("State due diligence mailing, 80 accounts (500 minimum applies)", 1, 500)])
inv("2011-10", *after("2011-10"), [adm, L("DRS statements and advices", 1200, "0.25", 300, 360)], "MATH")

# ---------------------------------------------------------------- C06 pipeline transport
contract("C06", "Marathon Pipe Line LLC", "Marathon Petroleum Company LP", "USD", {
    "P1": ("Cadiz/Scio to MPC Canton is 2.26 per barrel", 21, "MPC Canton $ 2.26"),
    "P2": ("Cadiz/Scio to Hammond is 6.96 per barrel", 22, "Hammond $ 6.96"),
    "P4": ("Due date at least 15 days after the invoice", 5, "within fifteen (15) Days of the invoice date"),
}, ["Assumption: the request-form rates apply for 2017-07 to 2018-03; annual FERC indexing is ignored."])
can = lambda n, rate="2.26", ok=None: L("Transport Cadiz/Scio to MPC Canton, barrels", n, rate, ok)
ham = lambda n, rate="6.96", ok=None: L("Transport Cadiz/Scio to Hammond, barrels", n, rate, ok)
ship6 = lambda m, terms=15: after(m, 4, terms)
inv("2017-07", *ship6("2017-07"), [can(620000), ham(310000)])
inv("2017-08", *ship6("2017-08"), [can(618500), ham(305200)])
inv("2017-09", *ship6("2017-09"), [can(600000, "2.36", 1356000)], "P1")
inv("2017-10", *ship6("2017-10"), [can(615750), ham(298400)])
inv("2017-11", *ship6("2017-11"), [ham(300000, "7.69", 2088000)], "P2")
inv("2017-12", *ship6("2017-12"), [L("Transport Cadiz/Scio to MPC Canton, barrels", 610000, "2.26", 1378600, 1387600)], "MATH")
inv("2018-01", *ship6("2018-01", 7), [can(622000), ham(301000)], "P4")
inv("2017-08", *after("2017-10", 18, 15), [can(618500), ham(305200)], "DUP", "Repeats INV02.", void=True)
inv("2018-02", *ship6("2018-02"), [can(560000), ham(280000)])

# ---------------------------------------------------------------- C07 tank truck accessorials
contract("C07", "Enterprise Transportation Company", "Enterprise Products Operating L.P.", "USD", {
    "E1": ("Loading detention: 2 hours free, then 12.50 per half hour", 13, "two (2) hours will be allowed for"),
    "E2": ("Unloading detention: 3 hours free, then 50 per hour", 13, "$50.00 per hour"),
    "E3": ("Deadhead 1.25 per mile, minimum 100 per vehicle", 13, "one hundred twenty-five cents"),
    "E4": ("Spotting 35 per hour, minimum 140 per tractor", 13, "minimum charge of $140.00 per tractor"),
    "E5": ("Two-driver expedited service is 120", 13, "a charge of $120.00 shall apply"),
    "E6": ("Weekday layover 160 single driver, 240 team", 14, "$160.00 for a single-driver operation"),
    "E7": ("Stainless steel pump is 50", 14, "Steel Pump, a charge of $50.00"),
}, ["Accessorial charges only; line-haul rate appendices are not in the contract. Payable on receipt.",
    "Contract dated 1998-06-01."])
load = lambda h, n, ok=None: L(f"Loading detention, {h} h on site (billed half hours)", n, "12.50", ok)
unload = lambda h, n, rate=50, ok=None: L(f"Unloading detention, {h} h on site (billed hours)", n, rate, ok)
dead = lambda mi, rate="1.25", ok=None: L("Deadhead tractor, miles", mi, rate, ok)
pump = lambda rate=50, ok=None: L("Stainless steel pump", 1, rate, ok)
trip = lambda ref, day, lines, fail=None, note="", void=False: inv(
    f"shipment {ref}, {day}", plus(day, 3), plus(day, 3), lines, fail, note, void)
trip("SH-4101", "1998-06-09", [load("4.0", 4), dead(220)])
trip("SH-4117", "1998-07-14", [unload("5.0", 2), pump()])
trip("SH-4130", "1998-08-05", [load("3.5", 7, "37.50")], "E1")
trip("SH-4152", "1998-09-17", [unload("6.0", 3, 65, 150)], "E2")
trip("SH-4168", "1998-10-02", [L("Deadhead tractor, 40 miles (minimum per vehicle applies)", 1, 100), L("Spotting, 2 h (minimum per tractor applies)", 1, 140)],
     note="40 miles x 1.25 is below the 100 minimum, so 100 is billed.")
trip("SH-4175", "1998-11-11", [dead(300, "1.65", 375)], "E3")
trip("SH-4190", "1998-12-08", [L("Overnight layover, weekday, single driver", 1, 240, 160)], "E6")
trip("SH-4203", "1999-01-19", [load("3.0", 2), pump(75, 50)], "E7")
trip("SH-4101", "1998-06-09", [load("4.0", 4), dead(220)], "DUP", "Repeats INV01.", True)
trip("SH-4221", "1999-02-23", [L("Overnight layover, weekday, two-driver team", 1, 240),
                               L("Two-driver expedited service", 1, 120)])

# ---------------------------------------------------------------- C08 note programme servicing
contract("C08", "Redwater LLC", "Twin Cities Power Holdings, LLC", "USD", {
    "R1": ("Service fee 7.50 per note (maximum outstanding in the month)", 9, "monthly service fee of $7.50 per note"),
    "R2": ("Minimum monthly service fee 2,500", 9, "monthly minimum of $2,500"),
    "R3": ("Investment kit fulfilment 2.00 each", 9, "$2.00 per investment kit mailed"),
    "R4": ("Postcards 1.00 per address, maximum 10,000 per project", 9, "maximum per project"),
}, ["The agreement date is blank ('2012'); invoices start 2012-06."])
svc = lambda n, rate="7.50", ok=None: L("Monthly service fee, notes outstanding (maximum)", n, rate, ok)
floor = lambda amt, ok=None: L("Adjustment to monthly minimum", 1, amt, ok)
kit = lambda n, rate=2, ok=None: L("Investment kits mailed", n, rate, ok)
card = lambda n, ok=None: L("Bonus offer postcards, addresses", n, 1, ok)
inv("2012-06", *after("2012-06"), [svc(420), kit(150)])
inv("2012-07", *after("2012-07"), [svc(250), floor(625)])
inv("2012-08", *after("2012-08"), [svc(460, "8.25", 3450)], "R1")
inv("2012-09", *after("2012-09"), [svc(480), card(12500), L("Credit: postcard project cap", 1, -2500)])
inv("2012-10", *after("2012-10"), [svc(510), card(13000, 10000)], "R4")
inv("2012-11", *after("2012-11"), [svc(530), kit(220, "2.50", 440)], "R3")
inv("2012-12", *after("2012-12"), [svc(400), floor(500, 0)], "R2", "Fee already exceeds the 2,500 minimum.")
inv("2012-06", *after("2012-08", 22), [svc(420), kit(150)], "DUP", "Repeats INV01.", void=True)
inv("2013-01", *after("2013-01"), [svc(545), kit(90)])

# ---------------------------------------------------------------- C09 FX platform licence
contract("C09", "SFG Financial Corp (E-Path FX)", "551 FX IB Associates, LLC", "USD", {
    "F1": ("Per US$1M: 7.50 to 10bn, 7.00 to 20bn, 6.00 to 30bn, 5.50 to 50bn, then 5.00; the band "
           "reached applies to all volume", 9, "shall apply to all trades"),
    "F2": ("Technical support is 2,500 per month", 11, "$2,500 per month"),
    "F3": ("Due no earlier than the 20th of the following month", 9, "no later than the (20th) day"),
}, ["Agreement dated 2009-04-27; acceptance date is not stated, so invoices start 2009-06.",
    "The rate table itself is on page 8. Quantities are volume in US$ millions."])
use = lambda n, rate, ok=None: L("Platform user fee, notional volume in US$ millions", n, rate, ok)
sup = lambda rate=2500, ok=None: L("Technical support services, monthly", 1, rate, ok)


def month20(m, early=False):
    issued, _ = after(m, 2)
    return issued, issued[:8] + ("10" if early else "20")


inv("2009-06", *month20("2009-06"), [use(6200, "7.50"), sup()])
inv("2009-07", *month20("2009-07"), [use(12400, "7.00"), sup()])
inv("2009-08", *month20("2009-08"), [use(22500, "7.00", 135000), sup()], "F1", "22.5bn falls in the 6.00 band.")
inv("2009-09", *month20("2009-09"), [use(10000, "7.50", 70000), use(5000, "7.00", 35000), sup()], "F1",
    "15bn billed in slices; 7.00 applies to all of it, so 105,000 is due.")
inv("2009-10", *month20("2009-10"), [use(9100, "7.50"), sup(3000, 2500)], "F2")
inv("2009-11", *month20("2009-11"), [use(31000, "5.50"), sup()])
inv("2009-12", *month20("2009-12", True), [use(14000, "7.00"), sup()], "F3")
inv("2009-07", *after("2009-09", 25), [use(12400, "7.00"), sup()], "DUP", "Repeats INV02.", void=True)
inv("2010-01", *month20("2010-01"), [use(8000, "7.50"), sup()])

# ---------------------------------------------------------------- C10 mobile app hosting
contract("C10", "VOTOCAST, Inc.", "Vitalibis Inc", "USD", {
    "V1": ("Monthly fee by video views: to 9,999 free; 10,000-24,999 1,000; 25,000-49,999 1,500; "
           "over 50,000 2,000", 9, "License and Hosting Fees are as shown"),
    "V2": ("Billed after each month", 9, "billed after each month"),
    "V3": ("Implementation fees are zero", 9, "Implementation Fees for Branded Mobile Apps"),
}, ["Effective 2018-03-14."])
fee = lambda views, amt, ok=None: L(f"License and hosting fee ({views:,} video views)", 1, amt, ok)
inv("2018-04", *after("2018-04"), [fee(8200, 0)])
inv("2018-05", *after("2018-05"), [fee(14300, 1000)])
inv("2018-06", *after("2018-06"), [fee(24100, 1500, 1000)], "V1")
inv("2018-07", *after("2018-07"), [fee(31000, 1500)])
inv("2018-08", *after("2018-08"), [fee(27500, 1500), L("Implementation fee, API integration", 1, 2500, 0)], "V3")
inv("2018-09", "2018-09-17", "2018-10-17", [fee(33000, 1500)], "V2", "Dated before the month ended.")
inv("2018-10", *after("2018-10"), [fee(61000, 2000)])
inv("2018-11", *after("2018-11"), [fee(9400, 1000, 0)], "V1")
inv("2018-05", *after("2018-08", 24), [fee(14300, 1000)], "DUP", "Repeats INV02.", void=True)


def check_quotes():
    squash = lambda s: re.sub(r"\s+", "", s).lower()
    bad = []
    for c in CONTRACTS:
        pages = PdfReader(HERE / "contracts" / c["file"]).pages
        for rid, (_, page, quote) in c["rules"].items():
            if page and squash(quote) not in squash(pages[page - 1].extract_text()):
                found = [n for n, p in enumerate(pages, 1) if squash(quote) in squash(p.extract_text())]
                bad.append(f"{c['id']} {rid}: not on p{page}; found on {found}")
    if bad:
        raise SystemExit("\n".join(bad))


def draw(i, c, path):
    """Two layouts, alternating by contract."""
    alt = int(c["id"][1:]) % 2
    pdf = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    w, h = A4
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(50 if alt else 420, h - 60, "INVOICE")
    pdf.setFont("Helvetica", 10)
    y = h - 90
    for text in (f"Invoice number: {i['invoice_number']}", f"Invoice date: {i['invoice_date']}",
                 f"Due date: {i['due_date']}", f"Service period: {i['service_period']}",
                 f"From: {c['provider']}", f"To: {c['customer']}", f"Currency: {c['currency']}"):
        pdf.drawString(50, y, text)
        y -= 15
    y -= 15
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(50, y, "Description")
    for x, head in ((390, "Qty"), (460, "Rate"), (545, "Amount")):
        pdf.drawRightString(x, y, head)
    pdf.setFont("Helvetica", 9)
    for l in i["lines"]:
        y -= 18
        pdf.drawString(50, y, l["desc"])
        pdf.drawRightString(390, y, f"{l['qty']:,}")
        pdf.drawRightString(460, y, f"{D(l['rate']):,}")
        pdf.drawRightString(545, y, f"{l['billed']:,.2f}")
    y -= 30
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawRightString(545, y, f"TOTAL {c['currency']} {i['printed_total_cents'] / 100:,.2f}")
    pdf.setFont("Helvetica-Oblique", 8)
    pdf.drawCentredString(w / 2, 40, "SYNTHETIC INVOICE - FOR SOFTWARE TESTING ONLY - NOT A REQUEST FOR PAYMENT")
    pdf.save()


def main():
    check_quotes()
    by_id = {c["id"]: c for c in CONTRACTS}
    for i in INVOICES:
        # Every line must multiply out unless the invoice is meant to fail the arithmetic rule.
        wrong = any(cents(D(l["qty"]) * D(l["rate"])) != cents(l["billed"]) for l in i["lines"])
        assert wrong == (i["failed_rules"] == ["MATH"]), i["invoice_id"]
        assert i["overall"] == "fail" or i["difference_cents"] == 0, i["invoice_id"]
        assert all(r in by_id[i["contract"]]["rules"] for r in i["failed_rules"]), i["invoice_id"]
        draw(i, by_id[i["contract"]], HERE / i["file"])
        text = PdfReader(HERE / i["file"]).pages[0].extract_text()
        assert f"{i['printed_total_cents'] / 100:,.2f}" in text, i["invoice_id"]
    out = dict(
        note="Contracts are real (CUAD v1, CC BY 4.0); invoices are SYNTHETIC. Not yet reviewed by a second person.",
        contracts={c["id"]: dict(
            file="contracts/" + c["file"], provider=c["provider"], customer=c["customer"],
            currency=c["currency"], assumptions=c["notes"],
            rules={k: dict(rule=t, page=p) for k, (t, p, _) in c["rules"].items()}) for c in CONTRACTS},
        invoices=[{k: v for k, v in i.items() if k != "lines"} for i in INVOICES])
    (HERE / "expected.json").write_text(json.dumps(out, indent=1))
    fails = sum(i["overall"] == "fail" for i in INVOICES)
    print(f"{len(CONTRACTS)} contracts, {len(INVOICES)} invoices: {len(INVOICES) - fails} pass, {fails} fail")


if __name__ == "__main__":
    main()
