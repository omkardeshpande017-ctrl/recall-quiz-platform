"""Train and compare binary response predictors on chronological learner histories."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, log_loss, precision_score, recall_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier

from quizsite.personalization import DEFAULT_MODEL, DIFFICULTIES, FEATURES

SEED = 42
SCHEMA = ["student_id", "topic", "difficulty", "correct", "completed_at"]


def simulate():
    rng = np.random.default_rng(SEED)
    records = []
    for student in range(150):
        ability = rng.normal(0.6, 1.1)
        affinities = rng.normal(0, 0.55, 4)
        for turn in range(48):
            topic, difficulty = rng.integers(4), rng.integers(3)
            logit = ability + affinities[topic] + turn * 0.012 - (difficulty - 1) * 0.95
            correct = int(rng.random() < 1 / (1 + np.exp(-logit)))
            records.append((student, "Topic " + str(topic), DIFFICULTIES[difficulty], correct,
                            pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(hours=turn)))
    return pd.DataFrame(records, columns=SCHEMA)


def historical_features(data):
    rows = []
    for student, records in data.sort_values("completed_at").groupby("student_id"):
        total = correct = 0
        topics = defaultdict(lambda: [0, 0])
        for _, batch in records.groupby("completed_at", sort=True):
            accuracy = correct / total if total else 0.5
            for row in batch.itertuples(index=False):
                topic_correct, topic_total = topics[row.topic]
                topic_accuracy = topic_correct / topic_total if topic_total else accuracy
                if total >= 5:
                    rows.append([accuracy, total, topic_accuracy, row.difficulty, row.correct, student])
            for row in batch.itertuples(index=False):
                total += 1
                correct += row.correct
                topics[row.topic][0] += row.correct
                topics[row.topic][1] += 1
    return pd.DataFrame(rows, columns=[*FEATURES, "correct", "student_id"])


def split(data, fraction):
    first, second = next(GroupShuffleSplit(n_splits=1, test_size=fraction, random_state=SEED)
                         .split(data, groups=data["student_id"]))
    return data.iloc[first], data.iloc[second]


def evaluate(model, rows):
    x, y = rows[FEATURES], rows["correct"]
    predicted = model.predict(x)
    return {
        "accuracy": accuracy_score(y, predicted), "precision": precision_score(y, predicted, zero_division=0),
        "recall": recall_score(y, predicted, zero_division=0), "f1": f1_score(y, predicted, zero_division=0),
        "log_loss": log_loss(y, model.predict_proba(x), labels=[0, 1]),
        "confusion_matrix": confusion_matrix(y, predicted, labels=[0, 1]).tolist(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    data = pd.read_csv(args.csv) if args.csv else simulate()
    if not set(SCHEMA).issubset(data.columns):
        parser.error("CSV columns must include " + ", ".join(SCHEMA))
    data = data[SCHEMA].copy()
    data["completed_at"] = pd.to_datetime(data["completed_at"], utc=True, errors="coerce")
    if (data.isna().any().any() or not data["difficulty"].isin(DIFFICULTIES).all()
            or not data["correct"].isin([0, 1]).all()):
        parser.error("Every record needs a timestamp, Easy/Medium/Hard, and a binary correct label.")
    data["correct"] = data["correct"].astype(int)
    data = historical_features(data)
    if data["student_id"].nunique() < 10:
        parser.error("At least ten students with enough prior answers are needed.")
    train_validation, test = split(data, 0.2)
    train, validation = split(train_validation, 0.25)
    if any(rows["correct"].nunique() < 2 for rows in (train, validation, test)):
        parser.error("All partitions need both correct and incorrect responses.")
    estimators = {
        "prior": DummyClassifier(strategy="prior"),
        "tree": DecisionTreeClassifier(max_depth=5, min_samples_leaf=20, random_state=SEED),
        "forest": RandomForestClassifier(n_estimators=100, max_depth=8, min_samples_leaf=12, random_state=SEED),
        "logistic": LogisticRegression(max_iter=500, random_state=SEED),
    }
    pipelines, validation_metrics = {}, {}
    for name, estimator in estimators.items():
        preprocess = ColumnTransformer([
            ("numeric", StandardScaler(), FEATURES[:-1]),
            ("level", OneHotEncoder(handle_unknown="ignore"), ["difficulty"]),
        ])
        model = make_pipeline(preprocess, estimator).fit(train[FEATURES], train["correct"])
        pipelines[name], validation_metrics[name] = model, evaluate(model, validation)
    winner = min(validation_metrics, key=lambda name: validation_metrics[name]["log_loss"])
    selected = pipelines[winner].fit(train_validation[FEATURES], train_validation["correct"])
    data_kind = "Learner-response model" if args.csv else "Experimental model trained on simulated responses"
    report = {
        "data_kind": data_kind, "seed": SEED, "feature_schema": FEATURES, "selected": winner,
        "train_rows": len(train), "validation_rows": len(validation), "test_rows": len(test),
        "validation": validation_metrics, "held_out_test": evaluate(selected, test),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"schema_version": 1, "pipeline": selected, "data_kind": data_kind}, args.output)
    args.output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
