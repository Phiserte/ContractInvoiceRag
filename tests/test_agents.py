"""The agent loop with a scripted model: no network, no API key, no cost."""
import json

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

from contract_checker.agents.config import Settings
from contract_checker.agents.graph import without_repeated_clauses
from contract_checker.agents.run import audit

INV = "MV-200801-A"


class Scripted(GenericFakeChatModel):
    disable_streaming: bool = True  # the fake cannot stream a reply that is only a tool call

    def bind_tools(self, tools, **kw):
        return self


def call(name, **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c{id(args)}"}])


def report(line_nos, verdict="correct"):
    lines = [{"line_no": n, "status": "correct", "billed_amount": "1", "expected_amount": "1",
              "reason": "r", "citations": ["O p.47"]} for n in line_nos]
    return call("submit_report", verdict=verdict, lines=lines, summary="ok")


def run(*messages, **settings):
    seen = []
    model = Scripted(messages=iter(messages))
    result = audit(INV, model, Settings(**settings), emit=lambda t, end="\n": seen.append(t))
    return result, "".join(seen)


def test_tool_call_then_report_is_streamed():
    result, out = run(call("load_invoice", invoice_id=INV), report(range(1, 9)))
    assert result["verdict"] == "correct" and len(result["lines"]) == 8
    assert "-> load_invoice" in out and "<- load_invoice ok" in out


def test_tool_error_goes_back_to_the_model():
    result, out = run(call("load_invoice", invoice_id="nope"), report(range(1, 9)))
    assert "<- load_invoice FAILED" in out and result["verdict"] == "correct"


def test_incomplete_report_is_rejected_then_fixed():
    result, out = run(report([1]), report(range(1, 9)))
    assert "<- submit_report FAILED" in out and len(result["lines"]) == 8


def test_no_report_means_needs_review():
    result, _ = run(AIMessage("looks fine"), AIMessage("still fine"))
    assert result["verdict"] == "needs_review"


def test_model_crash_means_needs_review():
    result, _ = run()  # the script is empty, so the model call raises
    assert result["verdict"] == "needs_review" and "Audit failed" in result["summary"]


def test_cut_off_reply_runs_no_tools():
    cut = call("load_invoice", invoice_id=INV)
    cut.response_metadata = {"stop_reason": "max_tokens"}
    result, out = run(cut)
    assert result["verdict"] == "needs_review" and "->" not in out


def test_step_limit():
    result, _ = run(*[call("calculate", expression="1+1") for _ in range(20)], max_steps=6)
    assert "step limit" in result["summary"]


def test_spawned_helper_answers_the_auditor():
    result, out = run(call("spawn_agent", agent_name="clause_researcher", task="free hours?"),
                      AIMessage("3,500 hours, R p.29"), report(range(1, 9)))
    assert "<- spawn_agent ok" in out and result["verdict"] == "correct"


def test_unknown_helper_is_refused():
    result, out = run(call("spawn_agent", agent_name="root", task="x"), report(range(1, 9)))
    assert "<- spawn_agent FAILED" in out


def test_text_is_streamed_token_by_token():
    pieces = []
    model = Scripted(messages=iter([AIMessage("checking the rates now"), AIMessage("done")]),
                     disable_streaming=False)
    audit(INV, model, Settings(), emit=lambda t, end="\n": pieces.append(t))
    assert "checking" in pieces and "rates" in pieces  # separate chunks, not one message


def test_repeated_clauses_are_sent_only_once():
    def found(*texts):
        hits = json.dumps([{"text": t, "page": 1} for t in texts])
        return ToolMessage(hits, name="search_contract", tool_call_id="x")

    first, second = without_repeated_clauses([found("a", "b"), found("b", "c")])
    assert [h["text"] for h in json.loads(first.content)] == ["a", "b"]
    assert [h["text"][:12] for h in json.loads(second.content)] == ["(same clause", "c"]
