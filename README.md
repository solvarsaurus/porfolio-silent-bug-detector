<h1 align="center">Weekly Model Training Pipeline</h1>

<p align="center">
  <b>A GitHub Actions job that trains, tunes and packages a market-signal classifier every week.</b>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.9-3776AB?logo=python&logoColor=white">
  <img alt="scikit-learn" src="https://img.shields.io/badge/ml-scikit--learn-F7931E?logo=scikitlearn&logoColor=white">
  <img alt="Optuna" src="https://img.shields.io/badge/tuning-Optuna-4B8BBE">
  <img alt="GitHub Actions" src="https://img.shields.io/badge/ci-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white">
  <img alt="Status: experiment" src="https://img.shields.io/badge/status-experiment-orange">
</p>

> **Status: experiment.** The pipeline runs end to end, but it trains on **synthetic random data**, not market data. Its accuracy numbers mean nothing yet. See *Known issues*.

## What this is

One Python script, `cloud_training_pipeline.py`, and one scheduled workflow. Together they do an automated training run:

1. **Data.** Build hourly price candles for BTC/USDT, ETH/USDT and SOL/USDT. Today these are generated with a random walk; a real data source is a stub.
2. **Features.** For each pair, compute returns, RSI, MACD, Bollinger bands, ATR, a volume ratio, a trend flag and 10-step momentum.
3. **Labels.** Mark each hour as *up* if the price rises more than 2 % in the next 5 hours, *down* if it falls more than 2 %, and *flat* otherwise.
4. **Tuning.** Search random-forest settings with Optuna, scored by time-series cross-validation.
5. **Training and checks.** Train the final model, then report accuracy, a calibration error and a stability score.
6. **Packaging.** Save the model, the scaler and the metrics to `models/`.

## The workflow

`.github/workflows/train_model.yml` runs every Sunday at 02:00 UTC, or by hand from the Actions tab with three inputs:

| Input | Default | Meaning |
|-------|---------|---------|
| `experiment_name` | `github_actions` | Name used in the file names |
| `trials` | `50` | Number of Optuna trials |
| `model_type` | `random_forest` | `random_forest` or `gradient_boosting` |

It uploads `models/` and the logs as a build artifact, and a scheduled run also creates a GitHub release.

## Run it locally

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt optuna
python cloud_training_pipeline.py --experiment local_test --trials 10
```

The files appear in `models/` and the log in `logs/training_pipeline.log`.

## Known issues

These were found in a code review and are being fixed:

- The data is synthetic, but the log says it was fetched from a data service.
- On this data every label is *flat*, so the model always gives the same answer and the checks report 100 % accuracy. Nothing checks that more than one label class is present.
- `gradient_boosting` crashes, and the tuning step always tunes a random forest.
- The weekly release has no files attached, and the workflow does not request permission to create releases.
- `requirements.txt` lists many packages the script does not use and leaves out `optuna`, which it does use.

## Layout

```
cloud_training_pipeline.py        the pipeline
requirements.txt                  Python dependencies
.github/workflows/train_model.yml weekly training job
```
