"""Run from the project root with python -m scripts.evaluate_hotel_reranker."""
import asyncio
import math
import time
from decimal import Decimal
from statistics import mean
from uuid import uuid4

import mlflow
from core.config import get_settings
from services.hotel_recommendations import recommend_hotels
from services.hotel_reranker import rerank_hotels
from services.llm_client import OllamaClient

# Synthetic hotels. Each tuple contains name, review score, full price and description.
ROWS = [
    ("Old Town", "9.6", 810, "The history museum is 0.3 km away. Restaurant on site."),
    ("Cedar", "9.5", 750, "Beside a forest trail. A shopping mall is 2 km away."),
    ("City Square", "9.4", 800, "Next to a shopping mall. A castle is 3 km away."),
    ("Station", "9.4", 600, "Airport shuttle. Free parking."),
    ("Olive", "9.3", 710, "Three restaurants and a cooking school. Park 2 km away."),
    ("Fort", "9.2", 550, "Across from historic ruins. Market 2 km away."),
    ("Riverside", "9.1", 500, "In a riverside garden. Breakfast buffet."),
    ("Arcade", "9.0", 690, "Direct access to a bazaar and shops."),
    ("Gallery", "8.9", 520, "Historic landmark 1 km away. Lake 2 km away."),
    ("Kitchen", "8.8", 620, "Award-winning local cuisine and two restaurants."),
    ("Over budget", "9.9", 1500, "Museum, shopping mall, lake and restaurant."),
]
# Fixed judgments made before inference. 2 strong, 1 moderate, 0 no evidence.
# Keys refer to original row positions. These grades are never sent to Ollama.
LABELS = {
    "history": {0: 2, 2: 1, 5: 2, 8: 1},
    "shopping": {1: 1, 2: 2, 5: 1, 7: 2},
    "food": {0: 1, 4: 2, 6: 1, 9: 2},
    "nature": {1: 2, 4: 1, 6: 2, 8: 1},
}
BUDGET = Decimal("1000")
HOTELS = [
    dict(hotel_id=str(i), name=name, guest_score=Decimal(score),
         stay_total=Decimal(price), stars=5, currency="USD")
    for i, (name, score, price, _) in enumerate(ROWS)
]
DETAILS = {str(i): {"description": row[3]} for i, row in enumerate(ROWS)}


def dcg(grades):
    return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades[:5]))


def evaluate(hotels, interest, seconds, evidence, status):
    ids = [int(h["hotel_id"]) for h in hotels]
    grades = [LABELS[interest].get(i, 0) for i in ids]
    ideal = dcg(sorted(grades, reverse=True))
    violations = sum(
        h["stay_total"] > BUDGET or h["guest_score"] < 8
        or h["stars"] != 5 or h["currency"] != "USD" for h in hotels
    )
    metrics = {
        "precision_at_5": sum(g > 0 for g in grades[:5]) / 5,
        "ndcg_at_5": dcg(grades) / ideal if ideal else 0.0,
        "seconds": seconds,
        "constraint_violations": violations,
        "evidence_coverage_at_5": sum(bool(x) for x in evidence[:5]) / 5,
    }
    return dict(interest=interest, status=status, metrics=metrics,
                names=[h["name"] for h in hotels], grades=grades, evidence=evidence)


async def main():
    settings = get_settings()
    client = OllamaClient(settings)
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment("Hotel_Reranker_Evaluation")
    pair = uuid4().hex[:8]
    print("Model:", client.model, "Comparison:", pair)
    expected = sorted(h["hotel_id"] for h in HOTELS[:-1])
    for method in ("baseline", "ai"):
        results = []
        with mlflow.start_run(run_name=f"{method}-{pair}"):
            mlflow.log_params({"method": method, "comparison": pair,
                               "dataset": "synthetic_v1", "k": 5,
                               "model": client.model if method == "ai" else "none",
                               "timeout_s": settings.hotel_reranker_timeout if method == "ai" else 0})
            for interest in LABELS:
                start = time.perf_counter()
                hotels = recommend_hotels(HOTELS, 5, 8, BUDGET)
                if sorted(h["hotel_id"] for h in hotels) != expected:
                    raise ValueError("Unexpected baseline candidate set")
                evidence, status = [None] * len(hotels), "baseline"
                if method == "ai":
                    result = await rerank_hotels(
                        hotels, [interest], DETAILS, client,
                        timeout=settings.hotel_reranker_timeout,
                    )
                    hotels, evidence, status = result.hotels, result.evidence, result.status
                elapsed = time.perf_counter() - start
                if sorted(h["hotel_id"] for h in hotels) != expected:
                    raise ValueError("Invalid candidate set after ranking")
                row = evaluate(hotels, interest, elapsed, evidence, status)
                results.append(row)
                print(method, interest, status, row["metrics"], flush=True)
                mlflow.log_metrics({f"{interest}_{k}": v for k, v in row["metrics"].items()})
                mlflow.log_dict(row, f"results/{interest}.json")
            summary = {k: mean(r["metrics"][k] for r in results)
                       for k in results[0]["metrics"]}
            if method == "ai":
                summary["fallback_rate"] = mean(
                    r["status"] != "reranked" for r in results
                )
            mlflow.log_metrics(summary)
            print("AVERAGES", method, summary)


if __name__ == "__main__":
    asyncio.run(main())
