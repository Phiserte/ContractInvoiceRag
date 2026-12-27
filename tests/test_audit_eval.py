import runpy
from pathlib import Path

evaluation = runpy.run_path(str(Path(__file__).resolve().parents[1] / "eval" / "run_audit_eval.py"))


def report(verdict, billed="0", expected="0", status="correct"):
    line = {"status": status, "billed_amount": billed, "expected_amount": expected}
    return {"verdict": verdict, "summary": "", "lines": [line]}


def test_score():
    invoices = [{"invoice_id": n, "overall": o, "difference_cents": d, "failed_rules": []}
                for n, o, d in [("a", "fail", 20000), ("b", "fail", 100), ("c", "pass", 0),
                                ("d", "pass", 0), ("e", "pass", 0)]]
    result = evaluation["score"](invoices, {
        "a": report("incorrect", "CAD 280.00", "80", "incorrect"),
        "b": report("needs_review"), "c": report("incorrect", "5", None, "incorrect"),
        "d": report("correct")})
    assert result["scored"] == 4 and result["accuracy"] == 0.5
    assert [result["strict"][k] for k in ("tp", "fp", "fn", "tn")] == [1, 1, 1, 1]
    assert result["with_review_as_flag"]["recall"] == 1
    assert (result["amount_right"], result["caught"]) == (1, 1)
    assert evaluation["score"](invoices, {})["accuracy"] is None
