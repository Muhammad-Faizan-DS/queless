"""Trained scikit-learn wait-time prediction model for QueueLess (CPU-bound sync module).

Rationale for synchronous execution:
Model training and RandomForestRegressor inference are CPU-bound operations.
Exposing them through synchronous functions and `def` FastAPI endpoints allows
FastAPI/Starlette to dispatch them to the AnyIO worker threadpool without
blocking the main asyncio event loop.
"""

from pathlib import Path
import threading
from typing import Dict, Optional, Tuple

import joblib
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

from app.core.config import get_settings

_MODEL_CACHE: Dict[str, Dict[str, object]] = {}
_MODEL_CACHE_LOCK = threading.Lock()

FEATURE_NAMES = [
    "queue_length_ahead",
    "active_counters",
    "avg_service_duration_mins",
    "hour_of_day",
    "day_of_week",
    "is_holiday_eve",
]


def _generate_training_data(n_samples: int = 1200, seed: int = 42) -> Tuple[np.ndarray, np.ndarray]:
    """Generate realistic multi-industry queue waiting time training records."""
    rng = np.random.default_rng(seed)

    queue_length_ahead = rng.integers(0, 45, size=n_samples)
    active_counters = rng.integers(1, 8, size=n_samples)
    avg_service_duration_mins = rng.uniform(5.0, 45.0, size=n_samples)
    hour_of_day = rng.integers(8, 22, size=n_samples)
    day_of_week = rng.integers(0, 7, size=n_samples)
    is_holiday_eve = rng.integers(0, 2, size=n_samples)

    # Peak-hour congestion multiplier (10am-1pm & 5pm-8pm)
    peak_factor = np.where(
        ((hour_of_day >= 10) & (hour_of_day <= 13)) | ((hour_of_day >= 17) & (hour_of_day <= 20)),
        1.18,
        1.0,
    )
    # Weekend rush multiplier (Friday-Sunday)
    weekend_factor = np.where(day_of_week >= 4, 1.12, 1.0)
    holiday_factor = np.where(is_holiday_eve == 1, 1.15, 1.0)

    base_wait = (queue_length_ahead / np.maximum(active_counters, 1)) * avg_service_duration_mins
    noise = rng.normal(loc=0.0, scale=2.2, size=n_samples)
    y = np.maximum(0.0, base_wait * peak_factor * weekend_factor * holiday_factor + noise)

    X = np.column_stack(
        [
            queue_length_ahead,
            active_counters,
            avg_service_duration_mins,
            hour_of_day,
            day_of_week,
            is_holiday_eve,
        ]
    )
    return X, y


def get_model_artifact_path(version: str = "v1.0.0") -> Path:
    """Return path to persisted scikit-learn artifact."""
    settings = get_settings()
    settings.ML_ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    return settings.ML_ARTIFACT_DIR / f"wait_time_rf_{version}.joblib"


def clear_model_cache() -> None:
    """Invalidate the in-memory ML model cache."""
    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE.clear()


def train_wait_time_model(
    version: str = "v1.0.0",
    n_samples: int = 1200,
    historical_samples: Optional[Tuple[np.ndarray, np.ndarray]] = None,
) -> Dict[str, object]:
    """Train a RandomForestRegressor for queue wait-time estimation and save artifact.

    Uses real historical completed-token samples when available, blending with synthetic
    cold-start samples when fewer than 200 real observations exist.
    """
    real_count = 0
    if historical_samples is not None and len(historical_samples[0]) > 0:
        X_real, y_real = historical_samples
        real_count = len(X_real)
        if real_count >= 200:
            X, y = X_real, y_real
        else:
            X_syn, y_syn = _generate_training_data(n_samples=max(n_samples - real_count, 400))
            X = np.vstack([X_syn, X_real])
            y = np.concatenate([y_syn, y_real])
    else:
        X, y = _generate_training_data(n_samples=n_samples)

    total_samples = int(len(X))
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

    model = RandomForestRegressor(
        n_estimators=80,
        max_depth=12,
        random_state=42,
        n_jobs=1,
    )
    model.fit(X_train, y_train)
    preds = model.predict(X_test)

    mae = float(round(mean_absolute_error(y_test, preds), 3))
    r2 = float(round(r2_score(y_test, preds), 4))

    artifact_path = get_model_artifact_path(version)
    bundle = {"model": model, "mae": mae, "r2": r2, "version": version}
    joblib.dump(bundle, artifact_path)

    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE[str(artifact_path.resolve())] = bundle

    return {
        "model_name": "QueueLess WaitTime Predictor",
        "version": version,
        "algorithm": "RandomForestRegressor",
        "mae_minutes": mae,
        "r2_score": r2,
        "training_samples": total_samples,
        "historical_samples_used": real_count,
        "artifact_path": str(artifact_path),
    }


def load_or_train_model(artifact_path: str | None = None, version: str = "v1.0.0"):
    """Load persisted RandomForestRegressor artifact from in-memory cache or disk."""
    path = Path(artifact_path) if artifact_path else get_model_artifact_path(version)
    cache_key = str(path.resolve())
    with _MODEL_CACHE_LOCK:
        cached = _MODEL_CACHE.get(cache_key)
        if cached is not None:
            return cached

    if not path.exists():
        train_wait_time_model(version=version)
        path = get_model_artifact_path(version)
        cache_key = str(path.resolve())

    bundle = joblib.load(path)
    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE[cache_key] = bundle
    return bundle


def predict_wait_time(
    *,
    queue_length_ahead: int,
    active_counters: int,
    avg_service_duration_mins: float,
    hour_of_day: int,
    day_of_week: int,
    is_holiday_eve: bool,
    artifact_path: str | None = None,
) -> Dict[str, object]:
    """Run CPU-bound ML inference and compute tree-ensemble confidence bounds."""
    bundle = load_or_train_model(artifact_path=artifact_path)
    model: RandomForestRegressor = bundle["model"]

    features = np.array(
        [
            [
                float(queue_length_ahead),
                float(active_counters),
                float(avg_service_duration_mins),
                float(hour_of_day),
                float(day_of_week),
                1.0 if is_holiday_eve else 0.0,
            ]
        ]
    )

    if queue_length_ahead == 0:
        return {
            "predicted_wait_mins": 0.0,
            "confidence_interval_mins": [0.0, 2.0],
            "model_version": bundle["version"],
            "algorithm": "RandomForestRegressor",
        }

    tree_preds = np.array([tree.predict(features)[0] for tree in model.estimators_])
    mean_pred = max(0.0, float(np.mean(tree_preds)))
    low = max(0.0, float(np.percentile(tree_preds, 15)))
    high = max(low, float(np.percentile(tree_preds, 85)))

    return {
        "predicted_wait_mins": round(mean_pred, 1),
        "confidence_interval_mins": [round(low, 1), round(high, 1)],
        "model_version": bundle["version"],
        "algorithm": "RandomForestRegressor",
    }
