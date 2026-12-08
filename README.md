<p align="center">
  <img src="docs/assets/logo.jpg" alt="Logo: the letter S with an ESP32 board, wires and an SSD" width="180">
</p>

<h1 align="center">Weekly Model Training Pipeline</h1>

<p align="center">
  <b>A GitHub Actions job that trains, tunes and packages a market-signal classifier every week.</b>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="scikit-learn" src="https://img.shields.io/badge/ml-scikit--learn-F7931E?logo=scikitlearn&logoColor=white">
  <img alt="Optuna" src="https://img.shields.io/badge/tuning-Optuna-4B8BBE">
  <img alt="GitHub Actions" src="https://img.shields.io/badge/ci-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white">
  <img alt="Status: experiment" src="https://img.shields.io/badge/status-experiment-orange">
</p>

> **Status: experiment.** The pipeline runs end to end, but it trains on **synthetic random-walk data**, not market data. A random walk has nothing to predict, so test accuracy stays at the majority-class baseline. See *Known issues*.

## What this is

One Python script, `cloud_training_pipeline.py`, and one scheduled workflow. Together they do an automated training run:

1. **Data.** Generate hourly candles for BTC/USDT, ETH/USDT and SOL/USDT as random walks. The run logs `SYNTHETIC DATA`. There is no real data source, so `--synthetic` is required.
2. **Features.** Per pair: returns, RSI, MACD, Bollinger bands, ATR, a volume ratio, a trend flag and 10-step momentum.
3. **Labels.** *up* if the next 5 hours move more than 1 x the rolling standard deviation of past 5-hour returns, *down* for the same move below zero, otherwise *flat*. The run fails if fewer than 2 label classes appear.
4. **Tuning.** Optuna searches the settings of the chosen model (`random_forest` or `gradient_boosting`), scored by time-series cross-validation on the training rows.
5. **Split.** The last 20 % of the time range is the test set. Every test row is later than every training row of its pair.
6. **Output.** `models/<name>_model.pkl` and `models/<name>_metrics.json`, which includes the majority-class baseline.

## How it works

```mermaid
flowchart LR
  subgraph T[Trigger]
    A["Schedule: Sunday 02:00 UTC"] --> C
    B["Manual run with inputs"] --> C
  end
  subgraph CI[GitHub Actions job]
    C["pytest tests"] --> D{Tests pass?}
    D -- no --> X[Job fails]
    D -- yes --> E["Generate synthetic candles"]
  end
  subgraph P[cloud_training_pipeline.py]
    E --> F["Features per pair"]
    F --> G["Labels: move vs rolling std"]
    G --> H{">= 2 label classes?"}
    H -- no --> X
    H -- yes --> I["Split by time: 80 / 20"]
    I --> J["Optuna tuning with CV"]
    J --> K["Train final model"]
    K --> L["Test accuracy and baseline"]
  end
  L --> M[("models/ model.pkl + metrics.json")]
  M --> N["Upload workflow artifact, 30 days"]
```

## The workflow

`.github/workflows/train_model.yml` runs every Sunday at 02:00 UTC, or by hand from the Actions tab:

| Input | Default | Meaning |
|-------|---------|---------|
| `experiment_name` | `weekly_auto` | Name used in the file names. Only `A-Za-z0-9_-`. |
| `trials` | `50` | Number of Optuna trials |
| `model_type` | `random_forest` | Choice: `random_forest` or `gradient_boosting` |

It runs on Python 3.12 with `contents: read` permission only. It runs the tests, trains, and uploads the model and metrics as a build artifact. It does not publish a release, because the model comes from synthetic data. The actions are pinned to commit SHAs.

## Run it locally

Python 3.12 or 3.13.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python cloud_training_pipeline.py --synthetic --experiment local_test --trials 10
python -m pytest -q tests
```

The files appear in `models/` and the log in `logs/training_pipeline.log`.

Example output of a real run with `--trials 3` (random forest):

```
WARNING: SYNTHETIC DATA: random walks, not market data. The model has no real value.
INFO: rows: train 11736, test 2937; label counts {0: 9774, 1: 2527, -1: 2372}
INFO: best CV accuracy 0.6374, params {'n_estimators': 144, 'max_depth': 12, ...}
INFO: test accuracy 0.6660 (majority baseline 0.6697)
```

The model does no better than always guessing *flat*. That is correct for a random walk.

## Tests

`tests/test_pipeline.py` checks that all three label classes appear, that a single class fails loudly, that the split is chronological, that both model types train end to end with 2 trials, and that an experiment name like `x; rm -rf /` is rejected.

## Known issues

- There is no real data source. The model is trained on random walks and is not a usable trading model.
- The tests ran on Python 3.13 only. The workflow uses 3.12, and the pinned packages support both.

## Layout

```
cloud_training_pipeline.py        the pipeline
tests/test_pipeline.py            pytest checks
requirements.txt                  runtime dependencies (pinned)
requirements-dev.txt              adds pytest
.github/workflows/train_model.yml weekly training job
```
