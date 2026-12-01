from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import os

import joblib
import pandas as pd

DIFFICULTIES = ("Easy", "Medium", "Hard")
FEATURES = ["prior_accuracy", "prior_attempts", "topic_accuracy", "difficulty"]
DEFAULT_MODEL = Path(__file__).resolve().parents[1] / "artifacts" / "difficulty-v1.joblib"


def summary(attempts):
    topics = defaultdict(lambda: {"correct": 0, "count": 0, "quizzes": 0, "seconds": 0})
    difficulty = defaultdict(lambda: {"correct": 0, "count": 0})
    series = []
    scores = []
    total, correct = 0, 0
    for attempt in attempts:
        size = len(attempt.responses)
        total += size
        correct += attempt.score
        scores.append(attempt.percentage)
        row = topics[attempt.quiz.topic]
        row["correct"] += attempt.score
        row["count"] += size
        row["quizzes"] += 1
        row["seconds"] += attempt.seconds
        difficulty[attempt.quiz.difficulty]["correct"] += attempt.score
        difficulty[attempt.quiz.difficulty]["count"] += size
        series.append({"date": attempt.completed_at.isoformat() + "Z", "score": attempt.percentage})
    for row in topics.values():
        row["accuracy"] = round(100 * row["correct"] / row["count"], 1)
        row["average_seconds"] = round(row["seconds"] / row["count"], 1)
        row["mistakes"] = row["count"] - row["correct"]
    for row in difficulty.values():
        row["accuracy"] = round(100 * row["correct"] / row["count"], 1)
    return {
        "quizzes": len(attempts), "average": round(sum(scores) / len(scores), 1) if scores else None,
        "highest": max(scores, default=None), "answered": total, "correct": correct,
        "topics": dict(topics), "difficulty": dict(difficulty), "progress": series,
    }


@lru_cache(maxsize=2)
def load_artifact(path):
    return joblib.load(path)


def estimate(stats, topic):
    path = Path(os.getenv("DIFFICULTY_MODEL", str(DEFAULT_MODEL)))
    if stats["answered"] < 5 or not path.is_file():
        return {"level": "Medium", "method": "Default practice level"}
    record = stats["topics"].get(topic, {})
    accuracy = stats["correct"] / stats["answered"]
    rows = pd.DataFrame([
        [accuracy, stats["answered"], record["correct"] / record["count"] if record else accuracy, level]
        for level in DIFFICULTIES
    ], columns=FEATURES)
    artifact = load_artifact(path)
    probabilities = artifact["pipeline"].predict_proba(rows)[:, 1]
    best = min(range(len(DIFFICULTIES)), key=lambda index: abs(probabilities[index] - 0.70))
    return {
        "level": DIFFICULTIES[best], "method": artifact["data_kind"],
        "probabilities": dict(zip(DIFFICULTIES, map(float, probabilities))),
    }


def recommend(stats, revise_below=50, advance_above=75):
    ordered = sorted(stats["topics"].items(), key=lambda item: (item[1]["accuracy"], -item[1]["count"]))
    if not ordered:
        return {"topic": None, "action": "Complete a quiz to start tracking your progress.", "difficulty": estimate(stats, "")}
    topic, row = ordered[0]
    accuracy = row["accuracy"]
    if row["count"] < 5:
        action = "Try more questions to establish a baseline."
    elif accuracy < revise_below:
        action = "Review the source material and retry missed concepts."
    elif accuracy <= advance_above:
        action = "Practise this topic again to reinforce recall."
    else:
        action = "Try a more challenging quiz."
    return {"topic": topic, "action": action, "accuracy": accuracy, "difficulty": estimate(stats, topic)}
