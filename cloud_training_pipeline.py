#!/usr/bin/env python3
"""Train a 3-class (down/flat/up) signal classifier on SYNTHETIC hourly candles."""

import argparse
import json
import logging
import re
import time
from pathlib import Path

import joblib
import numpy as np
import optuna
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import TimeSeriesSplit, cross_val_score

logger = logging.getLogger("pipeline")

PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
FEATURES = ["returns", "rsi", "macd", "macd_signal", "bb_upper", "bb_lower",
            "atr", "volume_ratio", "trend", "momentum"]
HORIZON = 5          # label looks this many hours ahead
THRESHOLD_K = 1.0    # move must exceed K x rolling std of past 5-step returns


def validate_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(f"experiment name must match [A-Za-z0-9_-]+: {name!r}")
    return name


def make_synthetic(rows_per_pair: int = 5000, seed: int = 42) -> pd.DataFrame:
    """Random-walk candles, one contiguous series per pair."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2020-01-01", periods=rows_per_pair, freq="h")
    frames = []
    for pair in PAIRS:
        close = 100 * np.exp(np.cumsum(rng.normal(0, 0.005, rows_per_pair)))
        spread = np.abs(rng.normal(0, 0.003, rows_per_pair)) * close
        frames.append(pd.DataFrame({
            "timestamp": ts, "pair": pair, "close": close,
            "high": close + spread, "low": close - spread,
            "volume": rng.integers(1_000, 10_000, rows_per_pair)}))
    return pd.concat(frames, ignore_index=True)


def _features(d: pd.DataFrame) -> pd.DataFrame:
    c = d["close"]
    delta = c.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    macd = c.ewm(span=12).mean() - c.ewm(span=26).mean()
    sma, std = c.rolling(20).mean(), c.rolling(20).std()
    prev = c.shift()
    tr = pd.concat([d["high"] - d["low"], (d["high"] - prev).abs(),
                    (d["low"] - prev).abs()], axis=1).max(axis=1)
    out = pd.DataFrame({
        "returns": c.pct_change(),
        "rsi": 100 - 100 / (1 + gain / loss),
        "macd": macd,
        "macd_signal": macd.ewm(span=9).mean(),
        "bb_upper": sma + 2 * std,
        "bb_lower": sma - 2 * std,
        "atr": tr.rolling(14).mean(),
        "volume_ratio": d["volume"] / d["volume"].rolling(20).mean(),
        "trend": (c > sma).astype(int),
        "momentum": c.pct_change(10)})
    # Label: future 5-step return against k x rolling std of PAST 5-step returns.
    past = c.pct_change(HORIZON)
    future = c.pct_change(HORIZON).shift(-HORIZON)
    thr = THRESHOLD_K * past.rolling(100).std()
    out["label"] = np.where(future > thr, 1, np.where(future < -thr, -1, 0))
    out["valid"] = future.notna() & thr.notna()
    return out


def build_dataset(raw: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for _, d in raw.sort_values("timestamp").groupby("pair", sort=False):
        f = _features(d)
        f[["timestamp", "pair"]] = d[["timestamp", "pair"]]
        parts.append(f)
    df = pd.concat(parts)
    df = df[df.pop("valid")].dropna()
    return df.sort_values("timestamp", kind="stable").reset_index(drop=True)


def check_classes(df: pd.DataFrame) -> None:
    classes = np.unique(df["label"])
    if len(classes) < 2:
        raise ValueError(f"need at least 2 label classes, found {classes.tolist()}")


def split_chronological(df: pd.DataFrame, test_size: float = 0.2):
    cut = df["timestamp"].iloc[int(len(df) * (1 - test_size))]
    return df[df["timestamp"] < cut], df[df["timestamp"] >= cut]


def make_model(model_type: str, params: dict):
    if model_type == "random_forest":
        return RandomForestClassifier(**params, random_state=42, n_jobs=-1)
    return GradientBoostingClassifier(**params, random_state=42)


def tune(model_type: str, X, y, trials: int) -> tuple:
    def objective(trial):
        params = {
            "n_estimators": trial.suggest_int("n_estimators", 50, 300),
            "max_depth": trial.suggest_int("max_depth", 3, 12 if model_type == "random_forest" else 6),
            "min_samples_split": trial.suggest_int("min_samples_split", 2, 50),
            "min_samples_leaf": trial.suggest_int("min_samples_leaf", 1, 20)}
        if model_type == "random_forest":
            params["max_features"] = trial.suggest_categorical("max_features", ["sqrt", "log2", None])
        return cross_val_score(make_model(model_type, params), X, y,
                               cv=TimeSeriesSplit(n_splits=3), scoring="accuracy").mean()

    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=42))
    study.optimize(objective, n_trials=trials)
    logger.info("best CV accuracy %.4f, params %s", study.best_value, study.best_params)
    return study.best_params, study.best_value


def run(name: str, model_type: str, trials: int, out_dir: Path = Path("models"),
        rows_per_pair: int = 5000) -> dict:
    validate_name(name)
    logger.warning("SYNTHETIC DATA: random walks, not market data. The model has no real value.")
    df = build_dataset(make_synthetic(rows_per_pair))
    check_classes(df)
    train, test = split_chronological(df)
    check_classes(train)
    logger.info("rows: train %d, test %d; label counts %s", len(train), len(test),
                df["label"].value_counts().to_dict())

    t0 = time.time()
    params, cv_acc = tune(model_type, train[FEATURES].values, train["label"].values, trials)
    model = make_model(model_type, params).fit(train[FEATURES].values, train["label"].values)
    pred = model.predict(test[FEATURES].values)
    majority = train["label"].value_counts().idxmax()
    metrics = {
        "synthetic": True, "model_type": model_type, "params": params,
        "features": FEATURES, "train_rows": len(train), "test_rows": len(test),
        "cv_accuracy": cv_acc,
        "test_accuracy": accuracy_score(test["label"], pred),
        "test_f1_weighted": f1_score(test["label"], pred, average="weighted"),
        "majority_baseline_accuracy": float((test["label"] == majority).mean()),
        "training_seconds": time.time() - t0}

    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out_dir / f"{name}_model.pkl")
    (out_dir / f"{name}_metrics.json").write_text(json.dumps(metrics, indent=2))
    return metrics


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--experiment", required=True, type=validate_name)
    ap.add_argument("--model-type", default="random_forest", choices=["random_forest", "gradient_boosting"])
    ap.add_argument("--trials", type=int, default=50)
    ap.add_argument("--synthetic", action="store_true",
                    help="use generated random-walk data (the only data source)")
    args = ap.parse_args()
    if not args.synthetic:
        ap.error("no real data source exists; pass --synthetic")
    if args.trials < 1:
        ap.error("--trials must be >= 1")

    Path("logs").mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s",
                        handlers=[logging.FileHandler("logs/training_pipeline.log"), logging.StreamHandler()])
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    result = run(args.experiment, args.model_type, args.trials)
    logger.info("test accuracy %.4f (majority baseline %.4f)",
                result["test_accuracy"], result["majority_baseline_accuracy"])
