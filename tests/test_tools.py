import pytest

from contract_checker.agents.tools import TOOLS
from contract_checker.tools.calculator import calculate
from contract_checker.tools.invoices import get_invoice, line_history
from contract_checker.tools.rates import lookup_rate, lookup_rates


@pytest.mark.parametrize("month,expected", [("2008-09", "0.075"), ("2008-10", "0.065")])
def test_rate_changes_with_amendment(month, expected):
    assert [r["amount"] for r in lookup_rate("O", "SC-02", month)] == [expected]


def test_hourly_code_returns_each_role_and_allowance():
    codes = {r["item_code"] for r in lookup_rate("R", "G1.4.1", "2020-06")}
    assert codes == {"HR-PM", "HR-SR", "HR-JR", "FREE-LABOUR-HOURS"}


def test_missing_rate_is_empty():
    assert lookup_rate("R", "G1.1.15", "2021-06") == []


def test_invoice_is_linked_to_contract_and_in_dollars():
    inv = get_invoice("MV-200801-A")
    assert inv["contract_id"] == "O"
    assert inv["lines"][1]["unit_price"] == "0.075"
    assert inv["lines"][1]["amount"] == "3749.93"


def test_history_holds_only_earlier_invoices():
    assert line_history("MV-200801-A", "SC-01") == []
    assert [r["invoice_id"] for r in line_history("MV-200803-A", "SC-01")] == ["MV-200801-A", "MV-200802-A"]


def test_unknown_invoice():
    with pytest.raises(ValueError):
        get_invoice("nope")


def test_calculator_is_exact():
    assert calculate("49999 * 0.075") == "3749.925"
    assert calculate("max(0, 100 - 250) + 0.1 + 0.2") == "0.3"


@pytest.mark.parametrize("bad", ["__import__('os')", "2 ** 999999", "open('x')", "a + 1"])
def test_calculator_rejects_code(bad):
    with pytest.raises(ValueError):
        calculate(bad)


def test_invoice_includes_figures_the_quantity_rules_need():
    assert "Cards enrolled or active (activity report): 59,232" in get_invoice("MV-200910-A")["stated_on_invoice"]


def test_many_rates_in_one_call():
    rates = lookup_rates("O", ["SC-01", "SC-02", "SC-01", "nope"], "2008-09")
    assert list(rates) == ["SC-01", "SC-02", "nope"] and rates["nope"] == []
    assert rates["SC-02"] == lookup_rate("O", "SC-02", "2008-09")


def test_load_invoice_brings_rates_and_double_billing():
    loaded = TOOLS["load_invoice"].func("MV-200902-B")
    assert loaded["earlier_invoices_for_same_month"] == ["MV-200902-A"]
    assert set(loaded["rates"]) == {l["code"] for l in loaded["lines"]}
