import json

from contract_checker.agents.config import Settings
from contract_checker.agents.run import audit
from tests.test_agents import INV, Scripted, call, report
from langchain_core.messages import AIMessage


def trace(tmp_path, monkeypatch, *messages):
    path = tmp_path / "trace.jsonl"
    monkeypatch.setenv("TRACE_FILE", str(path))
    audit(INV, Scripted(messages=iter(messages)), Settings(), emit=lambda *a, **k: None)
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_tools_are_linked_to_the_model_call_that_asked(tmp_path, monkeypatch):
    events = trace(tmp_path, monkeypatch, call("load_invoice", invoice_id="nope"), report(range(1, 9)))
    asked = next(e for e in events if e["event"] == "model_call.end")["requested_tools"][0]["tool_call_id"]
    tool = next(e for e in events if e["event"] == "tool.end")
    assert tool["tool_call_id"] == asked and tool["status"] == "error" and "nope" in tool["result"]
    assert len({e["trace_id"] for e in events}) == 1
    assert all(e["invoice_id"] == INV for e in events)


def test_helper_and_retrieval_are_nested_in_the_same_trace(tmp_path, monkeypatch):
    events = trace(tmp_path, monkeypatch,
                   call("spawn_agent", agent_name="clause_researcher", task="free hours?"),
                   call("search_contract", query="free hours", contract_id="R", service_date="2020-06-15"),
                   AIMessage("R p.29"), report(range(1, 9)))
    chunks = [e for e in events if e["event"] == "retrieval.chunk"]
    assert len(chunks) == 5 and chunks[0]["agent"] == "clause_researcher"
    assert {"doc_id", "page", "cosine", "vector_rank", "score"} <= set(chunks[0])
    assert len({e["trace_id"] for e in events}) == 1


def test_content_can_be_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACE_CONTENT", "off")
    events = trace(tmp_path, monkeypatch, call("load_invoice", invoice_id=INV), report(range(1, 9)))
    assert all(e.get(k, "[hidden]") == "[hidden]" for e in events for k in ("args", "result", "report"))
