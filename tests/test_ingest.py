"""Ingest, amendments and saved results, on a copy of the database with a scripted model."""

from langgraph.checkpoint.memory import InMemorySaver

from contract_checker import results
from contract_checker.agents.config import Settings
from contract_checker.chat import command, ingest_files, run_graph
from contract_checker.ingest import graph as ingest_graph
from contract_checker.ingest import readers, store
from contract_checker.tools.rates import lookup_rate
from test_agents import Scripted, call


PAGE = ("INVOICE T-1\nMetavante Corporation\nOriental Financial Group Inc.\n"
        "SC-01 hosting 1 38.00 38.00\nSubtotal 38.00\nTotal 38.00")
INVOICE = dict(number="T-1", seller="Metavante Corp.", buyer="Oriental Financial Group",
               invoice_date="2008-05-01", due_date="2008-05-31", service_month="2008-04",
               lines=[dict(code="SC-01", description="hosting", quantity=1, unit_price=38, amount=38)],
               subtotal=38, tax=0, total=38)


def ingest(tmp_path, monkeypatch, *messages, answers=("yes",)):
    file = tmp_path / "bill.pdf"
    file.write_bytes(b"not really a pdf")
    monkeypatch.setattr(ingest_graph, "read_pdf", lambda path: [PAGE])
    monkeypatch.setattr(ingest_graph.scan, "hidden_text", lambda path: [])  # the file is not a real PDF
    graph = ingest_graph.build_ingest(Scripted(messages=iter(messages)), Settings(), InMemorySaver())
    replies, seen = iter(answers), []
    config = {"configurable": {"thread_id": "t"}, "recursion_limit": 100}
    run_graph(graph, {"paths": [str(file)]}, config, lambda prompt: next(replies), seen.append)
    return graph.get_state(config).values["done"], "".join(seen)


def test_invoice_is_loaded_under_the_matching_contract(db, tmp_path, monkeypatch):
    done, _ = ingest(tmp_path, monkeypatch, call("Kind", kind="invoice"), call("Invoice", **INVOICE))
    assert done == ["bill.pdf: invoice T-1 loaded as part of contract O"]
    from contract_checker.tools.invoices import get_invoice
    assert get_invoice("T-1")["contract_id"] == "O"
    done, _ = ingest(tmp_path, monkeypatch)  # same file again: no model call, nothing paid
    assert done == ["bill.pdf: already ingested as T-1"]


def test_nothing_is_loaded_without_a_yes(db, tmp_path, monkeypatch):
    done, _ = ingest(tmp_path, monkeypatch, call("Kind", kind="invoice"), answers=("no",))
    assert done == ["stopped: nothing was loaded"] and not store.invoice_exists("T-1")


def test_figures_not_on_the_invoice_are_refused(db, tmp_path, monkeypatch):
    wrong = call("Invoice", **{**INVOICE, "total": 99})
    done, _ = ingest(tmp_path, monkeypatch, call("Kind", kind="invoice"), wrong, wrong)
    assert "not printed on the invoice" in done[0] and not store.invoice_exists("T-1")


def test_amendment_changes_the_rate_from_its_date(db):
    rate = dict(item_code="SC-01", description="hosting", unit="month", amount=50.0,
                valid_from="2009-01-01", valid_to="2014-11-30", page=1, quote="hosting is 50")
    store.add_amendment("TEST_A", dict(contract_id="O", effective_date="2009-01-01", rates=[rate], ended_codes=[],
                                       summary="new price"), "a.pdf", ["From 2009-01-01 hosting is 50 a month."])
    assert [r["amount"] for r in lookup_rate("O", "SC-01", "2008-12")] == ["38.0"]
    assert [r["amount"] for r in lookup_rate("O", "SC-01", "2009-01")] == ["50.0"]


def test_results_are_saved_but_failures_are_not(db):
    results.save({"invoice_id": "A", "verdict": "needs_review", "lines": [], "summary": "Audit failed: x"})
    results.save({"invoice_id": "B", "verdict": "correct", "lines": [], "summary": "ok"})
    assert list(results.load()) == ["B"]


def test_commands(db, tmp_path):
    seen = []
    for text in ("/status", "/contracts", "/invoices", "/help"):
        assert command(text, None, {}, input, seen.append)
    assert not command("/nope", None, {}, input, seen.append)
    assert "not audited" in "".join(seen) and ingest_files(str(tmp_path / "none")) == []


def test_sum_mismatch_is_a_warning_not_a_refusal():
    assert readers.sum_warnings(readers.Invoice(**{**INVOICE, "subtotal": 40})) != []
