"""Checks on extracted contracts, and the agent files. No network, no cost."""
from contract_checker.agents.registry import AGENTS
from contract_checker.onboarding.agent_tools import Proposal, problems

PAGES = ["The hosting fee is $1,175 per month."]


def proposal(**rate):
    base = {"item_code": "HOSTING", "description": "Hosting", "unit": "month", "amount": 1175,
            "valid_from": "2005-03-01", "valid_to": "2006-02-28", "page": 1, "quote": "fee is $1,175 per month"}
    return Proposal(provider="p", customer="c", start_date="2005-03-01", end_date="2006-02-28",
                    renewal="none stated", rates=[{**base, **rate}], open_questions=[])


def test_supported_rate_passes():
    assert problems(proposal(), PAGES) == []


def test_invented_quote_or_amount_is_refused():
    assert "quote is not on that page" in problems(proposal(quote="fee is $900"), PAGES)[0]
    assert "not written in the quote" in problems(proposal(amount=900), PAGES)[0]
    assert "no such page" in problems(proposal(page=2), PAGES)[0]


def test_agents_come_from_yaml():
    assert set(AGENTS) == {"auditor", "clause_researcher", "onboarding", "supervisor"}
    assert AGENTS["auditor"].submits == "submit_report"
