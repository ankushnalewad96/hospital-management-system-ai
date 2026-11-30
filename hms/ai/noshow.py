"""Explainable no-show risk model.

A logistic model with hand-calibrated coefficients based on factors widely
reported in outpatient no-show literature (lead time, prior no-shows, age,
self-pay, first visit, time of day). Coefficients can be re-fitted later on the
facility's own history via `fit_from_history`.
"""
import math
from datetime import datetime

COEFFS = {
    "intercept": -2.4,
    "lead_days": 0.045,         # per day between booking and visit (capped at 30)
    "prior_no_show_rate": 2.6,  # 0..1
    "young_adult": 0.35,        # 18-35
    "self_pay": 0.45,
    "first_visit": 0.30,
    "early_morning": 0.25,      # before 09:00
    "late_evening": 0.20,       # 18:00 or later
    "weekend": 0.25,            # Saturday / Sunday in the UAE
    "reminder_confirmed": -0.9,
}


def _sigmoid(x):
    return 1 / (1 + math.exp(-x))


def features(start_time, booked_at=None, age=None, prior_total=0, prior_no_shows=0,
             insured=True, reminder_confirmed=False):
    start = start_time if isinstance(start_time, datetime) else datetime.fromisoformat(start_time)
    booked = booked_at or datetime.now()
    if not isinstance(booked, datetime):
        booked = datetime.fromisoformat(booked)
    lead = max(0.0, min(30.0, (start - booked).total_seconds() / 86400))
    return {
        "lead_days": lead,
        "prior_no_show_rate": (prior_no_shows / prior_total) if prior_total else 0.0,
        "young_adult": 1.0 if age is not None and 18 <= age <= 35 else 0.0,
        "self_pay": 0.0 if insured else 1.0,
        "first_visit": 1.0 if prior_total == 0 else 0.0,
        "early_morning": 1.0 if start.hour < 9 else 0.0,
        "late_evening": 1.0 if start.hour >= 18 else 0.0,
        "weekend": 1.0 if start.weekday() in (5, 6) else 0.0,
        "reminder_confirmed": 1.0 if reminder_confirmed else 0.0,
    }


def predict(feats, coeffs=None):
    c = coeffs or COEFFS
    contributions = {k: c[k] * v for k, v in feats.items() if v}
    z = c["intercept"] + sum(contributions.values())
    p = _sigmoid(z)
    band = "high" if p >= 0.35 else "medium" if p >= 0.18 else "low"
    top = sorted(((k, v) for k, v in contributions.items() if v > 0), key=lambda kv: -kv[1])[:3]
    actions = []
    if band != "low":
        actions.append("Send WhatsApp/SMS reminder 24h and 2h before")
    if band == "high":
        actions.append("Call patient to confirm; consider overbooking this slot")
    return {
        "probability": round(p, 3),
        "band": band,
        "top_factors": [k for k, _ in top],
        "recommended_actions": actions,
    }


def fit_from_history(rows, epochs=300, lr=0.1):
    """Re-fit coefficients with plain gradient descent.

    rows: iterable of (features_dict, label) where label 1 = no-show.
    Returns a new coefficient dict (keeps defaults if no data).
    """
    rows = list(rows)
    if len(rows) < 30:
        return dict(COEFFS)
    keys = [k for k in COEFFS if k != "intercept"]
    w = dict(COEFFS)
    n = len(rows)
    for _ in range(epochs):
        grads = {k: 0.0 for k in COEFFS}
        for f, y in rows:
            p = _sigmoid(w["intercept"] + sum(w[k] * f.get(k, 0) for k in keys))
            err = p - y
            grads["intercept"] += err
            for k in keys:
                grads[k] += err * f.get(k, 0)
        for k in w:
            w[k] -= lr * grads[k] / n
    return w
