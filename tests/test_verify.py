"""The code check on the auditor's "correct" lines: a model that says everything is fine is not believed."""
from contract_checker.agents import verify as v
from contract_checker.agents.schemas import AuditReport, LineFinding
from contract_checker.onboarding.agent_tools import PaymentTerm, Proposal, problems
from contract_checker.tools.invoices import get_invoice
from test_agents import INV, report, run


def all_correct(invoice_id):
    lines = [LineFinding(line_no=l["line_no"], status="correct", billed_amount=l["amount"],
                         expected_amount=l["amount"], reason="r", citations=[])
             for l in get_invoice(invoice_id)["lines"]]
    return AuditReport(verdict="correct", lines=lines, summary="ok")


def check(monkeypatch, **changes):
    """Verify a clean invoice after changing what the database says about it."""
    lines = changes.pop("lines", {})
    invoice = get_invoice(INV)
    invoice["lines"][0].update(lines)
    invoice.update(changes)
    monkeypatch.setattr(v, "get_invoice", lambda i: invoice if i == INV else get_invoice(i))
    return v.verify(INV, all_correct(INV))


def test_clean_invoice_is_kept(monkeypatch):
    assert check(monkeypatch).verdict == "correct"


def test_a_model_that_marks_everything_correct_is_overruled(monkeypatch):
    monkeypatch.setattr(v, "contract_rates", lambda *a: [])  # nothing supports any price
    result, _ = run(report(range(1, 9)))
    assert result["verdict"] == "needs_review"
    assert {l["status"] for l in result["lines"]} == {"needs_review"}


def test_wrong_price_and_wrong_sum_are_caught(monkeypatch):
    out = check(monkeypatch, lines={"unit_price": "999999", "amount": "999999"})
    assert out.lines[0].status == "needs_review" and out.verdict == "needs_review"
    assert "do not add up" in out.summary


def test_a_line_billed_at_nothing_needs_no_rate(monkeypatch):
    out = check(monkeypatch, lines={"code": "NOPE", "unit_price": "0", "amount": "0"})
    assert out.lines[0].status == "correct"


def test_pass_through_needs_a_quoted_cost(monkeypatch):
    line = {"code": "NOPE", "qty": 1, "unit_price": "77.5", "amount": "77.5"}
    assert check(monkeypatch, lines=line).lines[0].status == "needs_review"
    quoted = ["Third-party invoice ABC-1: $77.50 (at cost)"]
    assert check(monkeypatch, lines=line, stated_on_invoice=quoted).lines[0].status == "correct"


def test_the_same_line_billed_twice_in_a_month_is_caught(monkeypatch):
    monkeypatch.setattr(v, "same_month_invoices", lambda i: [INV])
    assert "was billed on" in check(monkeypatch).lines[0].reason


def test_term_and_payment_days_come_from_the_approved_contract(monkeypatch):
    terms = {"start_date": "2000-01-01", "end_date": "2001-01-01", "payment_term": {"days": 400}}
    monkeypatch.setattr(v, "approved_terms", lambda c: terms)
    out = check(monkeypatch)
    assert "outside the first term" in out.lines[0].reason and "allows 400" in out.summary


def test_payment_term_must_be_quoted():
    pages = ["Fees are due in thirty (30) days. Hosting is $5."]
    rate = dict(item_code="H", description="h", unit="month", amount=5, valid_from="2020-01-01",
                valid_to="2021-01-01", page=1, quote="Hosting is $5")
    base = dict(provider="p", customer="c", start_date="2020-01-01", end_date="2021-01-01", renewal="none stated",
                rates=[rate], open_questions=[])
    good = PaymentTerm(days=30, page=1, quote="due in thirty (30) days")
    assert problems(Proposal(**base, payment_term=good), pages) == []
    bad = good.model_copy(update={"days": 3})
    assert "not written in the quote" in problems(Proposal(**base, payment_term=bad), pages)[0]
