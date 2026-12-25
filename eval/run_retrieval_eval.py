"""Question -> page evaluation. Run: python eval/run_retrieval_eval.py"""
import json
from pathlib import Path

from contract_checker.retrieval.search import search

QUESTIONS = Path(__file__).with_name("retrieval_questions.json")


def evaluate() -> list[dict]:
    results = []
    for q in json.loads(QUESTIONS.read_text()):
        hits = search(q["question"], q["contract_id"], q["service_date"], top_k=3)
        pages = [(h["doc_id"], h["page"]) for h in hits]
        expected = {tuple(e) for e in q["expected"]}
        rank = next((n for n, p in enumerate(pages, 1) if p in expected), None)
        results.append({**q, "got": pages, "rank": rank})
    return results


def main():
    results = evaluate()
    show = lambda ps: " ".join(f"{d}:{p}" for d, p in ps)
    print(f"{'#':>2}  {'rank':4}  {'expected':12} {'top 3':22} question")
    for r in results:
        print(f"{r['id']:>2}  {r['rank'] or 'MISS'!s:4}  {show(r['expected']):12} {show(r['got']):22} {r['question']}")
    n = len(results)
    top1 = sum(r["rank"] == 1 for r in results)
    top3 = sum(r["rank"] is not None for r in results)
    print(f"\ntop-1: {top1}/{n} = {top1 / n:.0%}\ntop-3: {top3}/{n} = {top3 / n:.0%}  (target >= 80%)")


if __name__ == "__main__":
    main()
