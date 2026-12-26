"""Synthetic experiment. Scores have no real-world interpretation."""

from functools import lru_cache

import numpy as np
import xgboost as xgb

FEATURES = ["amount_usd", "prior_60s", "age_days", "new_destination", "device_changed"]


@lru_cache
def train():
    rng = np.random.default_rng(42)
    n = 6000
    amount = rng.lognormal(6.6, 1.25, n).clip(1, 25000)
    count = rng.poisson(1.5, n)
    age = rng.integers(1, 400, n)
    new, device = rng.binomial(1, 0.25, (2, n))
    x = np.column_stack([amount, count, age, new, device])
    logit = (
        -4.7
        + 1.6 * (age < 30)
        + 1.3 * new
        + 1.8 * device
        + 1.4 * new * device
        + 0.68 * count
        + np.log1p(amount / 800)
    )
    y = rng.binomial(1, 1 / (1 + np.exp(-logit)))
    model = xgb.train(
        {
            "objective": "binary:logistic",
            "max_depth": 4,
            "eta": 0.12,
            "nthread": 1,
            "seed": 42,
        },
        xgb.DMatrix(x[:4800], label=y[:4800], nthread=1),
        75,
    )
    return model, x[4800:], y[4800:]


def assess(cents, prior, age, new, device):
    features = [cents / 100, prior, age, int(new), int(device)]
    score = round(float(train()[0].inplace_predict(np.asarray([features]))[0]) * 100, 2)
    checks = [
        (cents >= 500000, "Amount at least $5,000"),
        (prior >= 3, "Fourth or later request within 60 seconds"),
        (device, "Device changed"),
        (new and age < 30, "New destination on young account"),
        (score >= 55, "Model score at least 55"),
    ]
    return {
        "score": score,
        "signals": [label for match, label in checks if match],
        "features": dict(zip(FEATURES, features)),
    }


if __name__ == "__main__":
    model, x, y = train()
    p = model.inplace_predict(x)
    tp = int(((p >= 0.55) & (y == 1)).sum())
    print("Synthetic holdout, model only, threshold 0.55")
    print(
        {
            "rows": len(y),
            "positives": int(y.sum()),
            "flagged": int((p >= 0.55).sum()),
            "precision": round(tp / max(1, int((p >= 0.55).sum())), 3),
            "recall": round(tp / int(y.sum()), 3),
            "brier": round(float(np.mean((p - y) ** 2)), 4),
        }
    )
