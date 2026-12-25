"""Rate lookup: the contract price of an item in a given service month."""
import calendar
from datetime import date

from contract_checker.tools.db import query

# Invoices bill hourly work under a contract section; the rates table has one code per role.
HOURLY = {"G1.4.1": ("HR-PM", "HR-SR", "HR-JR"), "G1.4.2": ("HR-CO",)}
RELATED = {"SC-03": ("SC-03-FREE",), "G1.4.1": ("FREE-LABOUR-HOURS",), "G1.4.2": ("FREE-LABOUR-HOURS",)}


def lookup_rate(contract_id: str, code: str, service_month: str) -> list[dict]:
    """Every rate row for an item that is in force at any time during service_month (YYYY-MM).

    Amounts are in US dollars. An empty list means the contract data has no rate for this code.
    Several rows mean the caller must choose (role, volume tier, or a change within the month).
    """
    year, month = map(int, service_month.split("-"))
    first = date(year, month, 1).isoformat()
    last = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    codes = HOURLY.get(code, (code,)) + RELATED.get(code, ())
    marks = ",".join("?" * len(codes))
    rows = query(
        f"""SELECT item_code, description, unit, amount, valid_from, valid_to, source_doc, source_page
            FROM rates WHERE contract_id=? AND item_code IN ({marks}) AND valid_from<=? AND valid_to>=?
            ORDER BY item_code, valid_from, amount""",
        (contract_id, *codes, last, first))
    for r in rows:
        r["amount"] = str(r["amount"])
    return rows


def lookup_rates(contract_id: str, codes: list[str], service_month: str) -> dict[str, list[dict]]:
    """Contract rates for several item codes in one call. Pass every code on the invoice at once.

    Returns, per code, the rows in force at any time during service_month (YYYY-MM), in US dollars.
    An empty list means the contract data has no rate for that code. Several rows mean you must
    choose (role, volume tier, or a change within the month).
    """
    return {code: lookup_rate(contract_id, code, service_month) for code in dict.fromkeys(codes)}


def contract_rates(contract_id: str, service_month: str) -> list[dict]:
    """Every rate of one contract in force during the month, whatever its code."""
    codes = [r["item_code"] for r in query("SELECT DISTINCT item_code FROM rates WHERE contract_id=?", (contract_id,))]
    return [row for code in sorted(codes) for row in lookup_rate(contract_id, code, service_month)
            if row["item_code"] == code]
