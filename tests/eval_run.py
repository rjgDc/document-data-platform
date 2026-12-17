"""Evaluate document retrieval and extractive answering quality."""

from __future__ import annotations

import json
from pathlib import Path
from statistics import mean

from src.answering.service import AnswerService
from src.config import DatabaseConfig, PROJECT_ROOT
from src.database.connection import ConnectionManager
from src.database.retrieval_repository import RetrievalRepository
from src.retrieval.service import RetrievalService


EVALUATION_PATH = PROJECT_ROOT / "eval" / "questions.jsonl"
TOP_K = 3
MIN_SIMILARITY = 0.22


def load_cases(path: Path) -> list[dict]:
    """Load evaluation cases from a JSONL file."""

    return [
        json.loads(line)
        for line in path.read_text(
            encoding="utf-8"
        ).splitlines()
        if line.strip()
    ]


def search_parameters(case: dict) -> dict:
    """Extract retrieval parameters from an evaluation case."""

    return {
        "query": case["query"],
        "tenant_id": case["tenant_id"],
        "user_groups": case["user_groups"],
        "produkt": case["produkt"],
    }


def calculate_metrics(
    retrieved_docs: list[str],
    expected_docs: list[str],
    k: int,
) -> dict[str, float]:
    """Calculate retrieval metrics for one answerable query."""

    if not expected_docs:
        raise ValueError(
            "Retrieval metrics require relevant documents."
        )

    if k < 1:
        raise ValueError("k must be positive.")

    relevant = set(expected_docs)
    retrieved = retrieved_docs[:k]

    matched = relevant.intersection(retrieved)

    recall = len(matched) / len(relevant)
    hit_rate = float(bool(matched))

    reciprocal_rank = 0.0

    for rank, doc_id in enumerate(retrieved, start=1):
        if doc_id in relevant:
            reciprocal_rank = 1.0 / rank
            break

    return {
        "recall": recall,
        "hit_rate": hit_rate,
        "reciprocal_rank": reciprocal_rank,
    }


def evaluate_retrieval(
    repository: RetrievalRepository,
    retrieval: RetrievalService,
    cases: list[dict],
    mode: str,
    k: int = TOP_K,
) -> dict:
    """Evaluate one retrieval method on answerable queries."""

    results = []

    for case in cases:

        if not case["expected_docs"]:
            continue

        parameters = search_parameters(case)

        if mode == "fts":
            hits = repository.search_fts(
                **parameters,
                limit=k,
            )

        elif mode == "vector":
            hits = repository.search_vector(
                **parameters,
                limit=k,
                min_similarity=MIN_SIMILARITY,
            )

        elif mode == "hybrid":
            hits = retrieval.search_hybrid(
                **parameters,
                limit=k,
            )

        else:
            raise ValueError(
                f"Unsupported retrieval mode: {mode}"
            )

        retrieved_docs = [
            hit["doc_id"]
            for hit in hits
        ]

        metrics = calculate_metrics(
            retrieved_docs=retrieved_docs,
            expected_docs=case["expected_docs"],
            k=k,
        )

        results.append(metrics)

    if not results:
        raise ValueError(
            "No answerable evaluation cases found."
        )

    return {
        "mode": mode,
        "cases": len(results),
        "recall": mean(
            result["recall"]
            for result in results
        ),
        "hit_rate": mean(
            result["hit_rate"]
            for result in results
        ),
        "mrr": mean(
            result["reciprocal_rank"]
            for result in results
        ),
    }


def evaluate_answering(
    answering: AnswerService,
    cases: list[dict],
    k: int = TOP_K,
) -> dict:
    """Evaluate answer status, source selection and abstention."""

    abstention_total = 0
    abstention_correct = 0
    answerable_total = 0
    answerable_correct = 0
    end_to_end_correct = 0

    details = []

    for case in cases:

        result = answering.answer(
            **search_parameters(case),
            response_mode="detailed",
            limit=k,
        )

        expected_docs = set(case["expected_docs"])

        actual_docs = {
            evidence["doc_id"]
            for evidence in result["evidence"]
        }

        status_correct = (
            result["status"] == case["expected_status"]
        )

        if case["expected_status"] == "abstained":

            abstention_total += 1

            correct = (
                status_correct
                and not actual_docs
                and not result["sources"]
            )

            abstention_correct += int(correct)

        else:

            answerable_total += 1

            correct = (
                status_correct
                and bool(actual_docs)
                and actual_docs.issubset(expected_docs)
            )

            answerable_correct += int(correct)

        end_to_end_correct += int(correct)

        details.append({
            "query": case["query"],
            "user_groups": case["user_groups"],
            "expected_status": case["expected_status"],
            "actual_status": result["status"],
            "expected_docs": sorted(expected_docs),
            "actual_docs": sorted(actual_docs),
            "answer": result["answer"],
            "correct": correct,
        })

    return {
        "abstention_correct": abstention_correct,
        "abstention_total": abstention_total,
        "answerable_correct": answerable_correct,
        "answerable_total": answerable_total,
        "end_to_end_correct": end_to_end_correct,
        "total": len(cases),
        "details": details,
    }


def main() -> None:
    """Run read-only evaluation against published documents."""

    cases = load_cases(EVALUATION_PATH)

    manager = ConnectionManager(
        DatabaseConfig.from_env()
    )

    with manager.connect() as connection:

        repository = RetrievalRepository(connection)

        retrieval = RetrievalService(
            repository,
            rrf_k=60,
            min_similarity=MIN_SIMILARITY,
        )

        answering = AnswerService(retrieval)

        print("\nRETRIEVAL EVALUATION")
        print(f"Top K: {TOP_K}")
        print(f"Minimum similarity: {MIN_SIMILARITY}")

        print(
            f"\n| Mode | Cases | Recall@{TOP_K} "
            f"| Hit Rate@{TOP_K} | MRR@{TOP_K} |"
        )

        print("| --- | --- | --- | --- | --- |")

        for mode in ("fts", "vector", "hybrid"):

            result = evaluate_retrieval(
                repository,
                retrieval,
                cases,
                mode,
            )

            print(
                f"| {mode} "
                f"| {result['cases']} "
                f"| {result['recall']:.4f} "
                f"| {result['hit_rate']:.4f} "
                f"| {result['mrr']:.4f} |"
            )

        result = evaluate_answering(
            answering,
            cases,
        )

        print("\nANSWER EVALUATION (HYBRID)")

        print(
            "Answerable source accuracy: "
            f"{result['answerable_correct']}/"
            f"{result['answerable_total']}"
        )

        print(
            "Abstention accuracy: "
            f"{result['abstention_correct']}/"
            f"{result['abstention_total']}"
        )

        print(
            "End-to-end source/status accuracy: "
            f"{result['end_to_end_correct']}/"
            f"{result['total']}"
        )

        print("\nCASE DETAILS")

        for index, detail in enumerate(
            result["details"],
            start=1,
        ):

            status = (
                "PASS" if detail["correct"] else "FAIL"
            )

            print(f"\n[{status}] Case {index}")
            print(f"Query: {detail['query']}")
            print(f"Groups: {detail['user_groups']}")
            print(
                f"Expected status: "
                f"{detail['expected_status']}"
            )
            print(
                f"Actual status: "
                f"{detail['actual_status']}"
            )
            print(
                f"Expected documents: "
                f"{detail['expected_docs']}"
            )
            print(
                f"Actual documents: "
                f"{detail['actual_docs']}"
            )
            print(f"Answer: {detail['answer']}")


if __name__ == "__main__":
    main()