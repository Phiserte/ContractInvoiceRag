"""Tool registry. To add a tool: write a typed function with a docstring and add it to TOOLS."""
import calendar
from datetime import date

from langchain_core.tools import tool

from contract_checker.onboarding.agent_tools import read_pages
from contract_checker.retrieval.search import search
from contract_checker.tools.calculator import calculate
from contract_checker.tools.invoices import get_invoice, line_history, same_month_invoices
from contract_checker.tools.rates import contract_rates, lookup_rates


def search_contract(query: str, contract_id: str, service_date: str) -> list[dict]:
    """Find contract and amendment clauses in force on service_date (YYYY-MM-DD).

    Returns up to 5 clauses with document id and page number. Results can miss the right
    clause, so try different wording before concluding that the contract says nothing.
    Ask in plain words about the rule; invoice item codes rarely appear in a contract.
    """
    return search(query, contract_id, service_date)


# Searches every audit needs. Running them here means the model cannot skip one or ask them one by one.
STANDARD_SEARCHES = (
    "term of the agreement, expiry and renewal",
    "free allowance included each month",
    "one-time fees, set-up fee and annual fee",
    "pass-through costs charged at actual cost",
    "services added, changed or terminated by amendment",
)


def standard_clauses(contract_id: str, service_month: str) -> list[dict]:
    """The clauses the standard searches find for this month, each listed once."""
    year, month = map(int, service_month.split("-"))
    day = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    found = {}
    for question in STANDARD_SEARCHES:
        for hit in search(question, contract_id, day):
            found.setdefault(hit["text"], {"doc_id": hit["doc_id"], "page": hit["page"], "text": hit["text"]})
    return list(found.values())


def load_invoice(invoice_id: str) -> dict:
    """The invoice, its rates, the usual contract clauses, and earlier invoices for the same month.

    rates has, per code, the rows in force during the service month, in US dollars. An empty list
    means there is no rate for that code. Several rows mean you must choose (role, volume tier, or
    a change within the month). clauses holds what the standard contract searches found: term,
    free allowances, one-time and annual fees, pass-through costs and amendments.
    """
    invoice = get_invoice(invoice_id)
    rates = lookup_rates(invoice["contract_id"], [l["code"] for l in invoice["lines"]], invoice["service_month"])
    unmatched = [code for code, rows in rates.items() if not rows]
    return {**invoice,
            "rates": rates,
            **({"all_contract_rates": contract_rates(invoice["contract_id"], invoice["service_month"])}
               if unmatched else {}),
            "clauses": standard_clauses(invoice["contract_id"], invoice["service_month"]),
            "earlier_invoices_for_same_month": same_month_invoices(invoice_id)}


TOOLS = {f.__name__: tool(f) for f in (load_invoice, lookup_rates, line_history, calculate, search_contract)}
TOOLS["read_pages"] = read_pages
