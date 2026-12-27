"""Scoped ids and tool limits, with a scripted model: no network and no cost."""
import json

from langchain_core.messages import AIMessage

from contract_checker.agents import policy
from contract_checker.agents.config import Settings
from contract_checker.agents.graph import build_graph, initial_state
from contract_checker.agents.registry import AGENTS
from contract_checker.agents.tools import TOOLS
from test_agents import INV, Scripted, call, report
from test_supervisor import chat


def audit_messages(*replies):
    graph = build_graph(AGENTS["auditor"], Scripted(messages=iter(replies)), Settings())
    state = initial_state("Audit.", INV, "R", "2008-01-31")
    return graph.invoke(state, {"recursion_limit": 40})["messages"]


def results(messages, name):
    return [m for m in messages if m.type == "tool" and m.name == name]


def test_ids_are_hidden_from_the_model():
    for name, visible in (("load_invoice", set()), ("line_history", {"code"}), ("search_contract", {"query"})):
        assert set(TOOLS[name].tool_call_schema.model_json_schema().get("properties", {})) == visible


def test_the_model_cannot_read_another_invoice_or_contract():
    messages = audit_messages(
        call("load_invoice", invoice_id="MV-200902-B"),
        call("search_contract", query="fees", contract_id="O", service_date="2030-01-01"), report(range(1, 9)))
    assert json.loads(results(messages, "load_invoice")[0].content)["invoice_id"] == INV
    found = json.loads(results(messages, "search_contract")[0].content)
    assert found and all(hit["doc_id"].startswith("R") for hit in found)


def test_limit_counts_across_model_replies(monkeypatch):
    monkeypatch.setitem(policy.LIMITS, "calculate", 2)
    messages = audit_messages(*[call("calculate", expression="1+1") for _ in range(3)], report(range(1, 9)))
    assert [m.status for m in results(messages, "calculate")] == ["success", "success", "error"]


def test_audits_in_separate_replies_still_need_a_yes():
    replies = []
    for _ in range(6):
        replies.append(call("audit_invoice", invoice_id="nope"))
    _, out = chat(*replies, AIMessage("stopped"), answer="no")
    assert "(6 for this request)" in out and out.count("-> audit_invoice") == 6


def test_only_inbox_files_can_be_onboarded():
    messages, _ = chat(call("onboard_contract", contract_id="X",
                            pdf_path="data/raw/contracts/Reynolds_TSA_real.pdf"), AIMessage("no"))
    refused = next(m for m in messages if m.type == "tool")
    assert refused.status == "error" and "inbox" in refused.content
