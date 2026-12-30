"""The onboarding agent's tools: read the uploaded contract, then submit what was found."""
import re
from datetime import date
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.prebuilt import InjectedState
from langgraph.types import Command
from pydantic import BaseModel, Field

from contract_checker.onboarding import store

PAGES_PER_CALL = 10


class Rate(BaseModel):
    item_code: str = Field(description="Code used in the contract, or a short code of your own such as HOSTING")
    description: str
    unit: str = Field(description="e.g. month, hour, card-month, 'free units per month'")
    amount: float
    valid_from: str = Field(description="YYYY-MM-DD")
    valid_to: str = Field(description="YYYY-MM-DD")
    page: int
    quote: str = Field(description="Words copied exactly from that page that state this amount")


class Clause(BaseModel):
    page: int
    quote: str = Field(description="Words copied exactly from that page")


class PaymentTerm(Clause):
    days: int = Field(description="Days after the invoice date that payment is due")


class Proposal(BaseModel):
    provider: str
    customer: str
    start_date: str = Field(description="YYYY-MM-DD")
    end_date: str = Field(description="YYYY-MM-DD, end of the first term")
    renewal: str = Field(description="What the contract says about renewal, or 'none stated'")
    rates: list[Rate]
    open_questions: list[str] = Field(description="Anything unclear that the reviewer must check")
    payment_term: PaymentTerm | None = Field(None, description="null if no number of days is stated")


def plain(text: str) -> str:
    return " ".join(text.split()).lower()


def quoted(clause: Clause, pages: list[str]) -> str | None:
    """What is wrong with a clause's page and quote. None if they hold."""
    if not 1 <= clause.page <= len(pages):
        return "there is no such page"
    if not clause.quote.strip() or plain(clause.quote) not in plain(pages[clause.page - 1]):
        return "the quote is not on that page"
    return None


def problems(proposal: Proposal, pages: list[str]) -> list[str]:
    """What is wrong with a proposal, judged by code alone."""
    found = []
    for name in ("start_date", "end_date"):
        try:
            date.fromisoformat(getattr(proposal, name))
        except ValueError:
            found.append(f"{name} is not a YYYY-MM-DD date")
    if not proposal.rates:
        found.append("no rates were given")
    if term := proposal.payment_term:
        if why := quoted(term, pages):
            found.append(f"payment_term: {why}")
        elif str(term.days) not in re.findall(r"\d+", term.quote):
            found.append(f"payment_term: {term.days} days is not written in the quote")
    for r in proposal.rates:
        label = f"{r.item_code} (page {r.page})"
        if not 1 <= r.page <= len(pages):
            found.append(f"{label}: there is no such page")
            continue
        if not r.quote.strip() or plain(r.quote) not in plain(pages[r.page - 1]):
            found.append(f"{label}: the quote is not on that page")
        numbers = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", r.quote)}
        if r.amount not in numbers and r.amount != 0:
            found.append(f"{label}: the amount {r.amount} is not written in the quote")
        try:
            if date.fromisoformat(r.valid_from) > date.fromisoformat(r.valid_to):
                found.append(f"{label}: valid_from is after valid_to")
        except ValueError:
            found.append(f"{label}: dates must be YYYY-MM-DD")
    return found


@tool
def read_pages(first_page: int, last_page: int, doc_id: Annotated[str, InjectedState("subject")]) -> str:
    """The text of the uploaded contract, pages first_page to last_page (at most 10 at a time)."""
    pages = store.get(doc_id)["pages"]
    if not 1 <= first_page <= last_page:
        raise ValueError("need 1 <= first_page <= last_page")
    last_page = min(last_page, first_page + PAGES_PER_CALL - 1, len(pages))
    return "\n".join(f"=== page {n} of {len(pages)} ===\n{pages[n - 1]}" for n in range(first_page, last_page + 1))


@tool
def submit_proposal(proposal: Proposal, doc_id: Annotated[str, InjectedState("subject")],
                    tool_call_id: Annotated[str, InjectedToolCallId]) -> Command:
    """Submit what the contract says, for a person to review."""
    if found := problems(proposal, store.get(doc_id)["pages"]):
        raise ValueError("fix these and submit again:\n" + "\n".join(found))
    store.save_proposal(doc_id, proposal.model_dump())
    return Command(update={"report": proposal.model_dump(),
                           "messages": [ToolMessage("Saved for review.", tool_call_id=tool_call_id)]})
