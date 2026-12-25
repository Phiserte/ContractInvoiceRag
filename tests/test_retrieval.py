import sys
from pathlib import Path

import pytest

from contract_checker.retrieval.search import search

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
from run_retrieval_eval import evaluate  # noqa: E402


def docs(contract_id, service_date):
    return {h["doc_id"] for h in search("monthly fee", contract_id, service_date, top_k=500)}


def test_result_fields():
    hit = search("hourly rate", "R", "2020-06-15")[0]
    assert set(hit) == {"text", "doc_id", "page", "section_hint", "score"}


@pytest.mark.parametrize("contract_id,day,expected", [
    ("R", "2020-12-31", {"R"}),
    ("R", "2021-01-01", {"R", "R_A1"}),          # effective date itself counts
    ("R", "2021-07-01", {"R", "R_A1", "R_A2"}),
    ("O", "2008-09-30", {"O"}),
    ("O", "2009-04-01", {"O", "O_A1", "O_A2"}),
])
def test_contract_and_date_filters(contract_id, day, expected):
    assert docs(contract_id, day) == expected


@pytest.mark.parametrize("contract_id", ["", None, "X", "R_A1"])
def test_contract_id_required(contract_id):
    with pytest.raises(ValueError):
        search("fee", contract_id, "2020-06-15")


def test_punctuation_is_not_fts_syntax():
    assert search('fee "G1.1.1" (2020) AND -', "R", "2020-06-15")


def test_search_does_not_read_ground_truth():
    source = (ROOT / "src/contract_checker/retrieval/search.py").read_text()
    assert "ground_truth" not in source and "data/eval" not in source


def test_right_page_in_top_3_for_80_percent():
    results = evaluate()
    assert len(results) == 20
    assert sum(r["rank"] is not None for r in results) >= 16
