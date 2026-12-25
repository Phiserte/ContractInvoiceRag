"""Supervisor routing, approval pause, streaming and circuit breaker with a scripted model."""
import json

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from contract_checker.agents.breaker import Breaker, CircuitOpen
from contract_checker.agents.config import Settings
from contract_checker.agents.graph import build_graph
from contract_checker.agents.registry import AGENTS
from contract_checker.chat import turn
from contract_checker.onboarding import store
from test_agents import Scripted, call, report

PROPOSAL = {"provider": "p", "customer": "c", "start_date": "2005-03-01", "end_date": "2006-02-28",
            "renewal": "none stated", "open_questions": [],
            "rates": [{"item_code": "H", "amount": 1, "unit": "month", "valid_from": "2005-03-01",
                       "valid_to": "2006-02-28", "page": 1, "quote": "q"}]}


def chat(*messages, answer="yes"):
    graph = build_graph(AGENTS["supervisor"], Scripted(messages=iter(messages)), Settings(), InMemorySaver())
    seen = []
    config = {"configurable": {"thread_id": "t"}, "recursion_limit": 40}
    turn(graph, "do it", config, lambda prompt: answer, seen.append)
    return graph.get_state(config).values["messages"], "".join(seen)


def test_routes_to_the_auditor_and_gets_the_report_back():
    messages, out = chat(call("audit_invoice", invoice_id="MV-200801-A"),
                         call("load_invoice", invoice_id="MV-200801-A"), report(range(1, 9)), AIMessage("done"))
    result = json.loads(next(m for m in messages if m.type == "tool").content)
    assert result["verdict"] == "correct" and result["invoice_id"] == "MV-200801-A"
    assert "-> audit_invoice" in out and "-> load_invoice" in out


@pytest.mark.parametrize("answer,approved", [("yes", True), ("no", False), ("", False)])
def test_only_the_persons_yes_approves(monkeypatch, answer, approved):
    saved = []
    monkeypatch.setattr(store, "get", lambda d: {"status": "waiting_for_review", "proposal": PROPOSAL})
    monkeypatch.setattr(store, "approve", lambda d: saved.append(d) or {"rates": 1})
    _, out = chat(call("approve_contract", contract_id="C01"), AIMessage("ok"), answer=answer)
    assert "Approve contract C01?" in out and saved == (["C01"] if approved else [])


def test_bad_pdf_path_is_an_error_the_model_sees():
    messages, _ = chat(call("onboard_contract", contract_id="X", pdf_path="../../etc/passwd"), AIMessage("no"))
    assert next(m for m in messages if m.type == "tool").status == "error"


def test_breaker_opens_then_lets_a_test_call_through():
    now = [0.0]
    breaker = Breaker(threshold=2, cooldown=10, clock=lambda: now[0])

    def fail():
        raise ConnectionError("down")

    for _ in range(2):
        with pytest.raises(ConnectionError):
            breaker.call(fail)
    with pytest.raises(CircuitOpen):
        breaker.call(lambda: 1)
    now[0] = 11
    assert breaker.call(lambda: 1) == 1 and breaker.opened_at is None
