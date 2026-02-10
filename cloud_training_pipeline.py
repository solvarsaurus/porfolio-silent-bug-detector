#!/usr/bin/env python3
"""
Cloud Training Pipeline for HIVE
Optimized for HIVE cloud infrastructure
"""

import os
import json
import time
import logging
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, asdict
import joblib
import hashlib
import requests
from pathlib import Path

# ML Libraries (full versions for cloud)
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.model_selection import TimeSeriesSplit, cross_val_score
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
import optuna  # For hyperparameter optimization

# Deep learning (optional, for advanced models)
try:
    import tensorflow as tf
    from tensorflow import keras
    TF_AVAILABLE = True
except ImportError:
    TF_AVAILABLE = False

# Setup logging to local directory (GitHub Actions compatible)
log_dir = Path('logs')
log_dir.mkdir(exist_ok=True)
log_file = log_dir / 'training_pipeline.log'

logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s: %(message)s',
    handlers=[
        logging.FileHandler(str(log_file)),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


@dataclass
class TrainingConfig:
    """Configuration for training job"""
    experiment_name: str
    model_type: str  # 'random_forest', 'gradient_boosting', 'neural_network'
    lookback_period: int = 100
    feature_dim: int = 25
    n_estimators: int = 200
    max_depth: int = 15
    min_samples_split: int = 10
    hyperparameter_tuning: bool = True
    n_trials: int = 50
    cross_validation_folds: int = 5
    test_size: float = 0.2
    quantization: bool = True
    target_device: str = 'raspberry_pi_zero'


@dataclass
class ModelMetrics:
    """Model performance metrics"""
    accuracy: float
    precision: float
    recall: float
    f1_score: float
    sharpe_ratio: float
    max_drawdown: float
    win_rate: float
    profit_factor: float
    calibration_error: float
    training_time: float
    feature_importance: Dict[str, float]


class HIVECloudTrainer:
    """
    Training pipeline optimized for HIVE cloud infrastructure
    """
    
    def __init__(self, config: TrainingConfig):
        self.config = config
        self.data_source = HIVEDataSource()
        self.model_registry = HIVEModelRegistry()
        
        # Use relative paths for GitHub Actions compatibility
        self.base_path = Path(".")
        self.data_path = self.base_path / "data"
        self.models_path = self.base_path / "models"
        self.experiments_path = self.base_path / "experiments"
        
        # Create directories
        for path in [self.data_path, self.models_path, self.experiments_path]:
            path.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"✓ HIVE Cloud Trainer initialized: {config.experiment_name}")
    
    def run_full_pipeline(self) -> str:
        """
        Execute complete training pipeline
        Returns: Model version ID
        """
        start_time = time.time()
        
        try:
            # 1. Fetch and prepare data
            logger.info("Step 1/6: Fetching historical data...")
            raw_data = self._fetch_historical_data()
            
            # 2. Feature engineering
            logger.info("Step 2/6: Engineering features...")
            features, labels = self._engineer_features(raw_data)
            
            # 3. Hyperparameter optimization
            if self.config.hyperparameter_tuning:
                logger.info("Step 3/6: Optimizing hyperparameters...")
                best_params = self._optimize_hyperparameters(features, labels)
            else:
                best_params = self._get_default_params()
            
            # 4. Train final model
            logger.info("Step 4/6: Training final model...")
            model, metrics = self._train_final_model(features, labels, best_params)
            
            # 5. Validate and test
            logger.info("Step 5/6: Validating model...")
            validation_results = self._validate_model(model, features, labels)
            
            # 6. Package for edge deployment
            logger.info("Step 6/6: Packaging for edge deployment...")
            model_package = self._package_for_deployment(model, metrics, validation_results)
            
            # Register with HIVE Model Registry
            model_version = self.model_registry.register(
                experiment_name=self.config.experiment_name,
                model_package=model_package,
                metrics=metrics,
                training_time=time.time() - start_time
            )
            
            logger.info(f"✓ Training pipeline complete: {model_version}")
            logger.info(f"  Accuracy: {metrics.accuracy:.2%}")
            logger.info(f"  Sharpe: {metrics.sharpe_ratio:.2f}")
            logger.info(f"  Training time: {metrics.training_time:.1f}s")
            
            return model_version
            
        except Exception as e:
            logger.error(f"Training pipeline failed: {e}")
            self._save_error_report(e)
            raise
    
    def _fetch_historical_data(self) -> pd.DataFrame:
        """Fetch historical data from HIVE data warehouse"""
        # Connect to HIVE data source
        # This could be S3, database, or HIVE-specific storage
        
        # For now, simulate data fetching
        # In production, this would query your HIVE data store
        
        logger.info("Connecting to HIVE data warehouse...")
        
        # Example: Fetch from HIVE S3 bucket or API
        # data = self.data_source.fetch(
        #     start_date='2020-01-01',
        #     pairs=self.config.pairs,
        #     timeframe='1h'
        # )
        
        # Placeholder: Generate synthetic data for demonstration
        np.random.seed(42)
        n_samples = 50000
        
        data = pd.DataFrame({
            'timestamp': pd.date_range('2020-01-01', periods=n_samples, freq='H'),
            'open': np.random.randn(n_samples).cumsum() + 50000,
            'high': np.random.randn(n_samples).cumsum() + 50100,
            'low': np.random.randn(n_samples).cumsum() + 49900,
            'close': np.random.randn(n_samples).cumsum() + 50000,
            'volume': np.random.randint(1000000, 10000000, n_samples),
            'pair': np.random.choice(['BTC/USDT', 'ETH/USDT', 'SOL/USDT'], n_samples)
        })
        
        logger.info(f"Fetched {len(data)} samples from HIVE")
        return data
    
    def _engineer_features(self, data: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
        """Engineer features from raw data"""
        features_list = []
        labels_list = []
        
        for pair in data['pair'].unique():
            pair_data = data[data['pair'] == pair].copy()
            
            # Technical indicators
            pair_data['returns'] = pair_data['close'].pct_change()
            pair_data['sma_20'] = pair_data['close'].rolling(20).mean()
            pair_data['sma_50'] = pair_data['close'].rolling(50).mean()
            pair_data['rsi'] = self._calculate_rsi(pair_data['close'], 14)
            pair_data['macd'], pair_data['macd_signal'] = self._calculate_macd(pair_data['close'])
            pair_data['bb_upper'], pair_data['bb_lower'] = self._calculate_bollinger_bands(pair_data['close'])
            pair_data['atr'] = self._calculate_atr(pair_data['high'], pair_data['low'], pair_data['close'])
            
            # Volume indicators
            pair_data['volume_sma'] = pair_data['volume'].rolling(20).mean()
            pair_data['volume_ratio'] = pair_data['volume'] / pair_data['volume_sma']
            
            # Trend features
            pair_data['trend'] = (pair_data['close'] > pair_data['sma_20']).astype(int)
            pair_data['momentum'] = pair_data['close'].pct_change(10)
            
            # Create feature matrix
            feature_cols = [
                'returns', 'rsi', 'macd', 'macd_signal',
                'bb_upper', 'bb_lower', 'atr', 'volume_ratio',
                'trend', 'momentum'
            ]
            
            # Create labels (future returns)
            pair_data['future_return'] = pair_data['close'].pct_change(5).shift(-5)
            pair_data['label'] = np.where(pair_data['future_return'] > 0.02, 1,
                                       np.where(pair_data['future_return'] < -0.02, -1, 0))
            
            # Drop NaN
            pair_data = pair_data.dropna()
            
            if len(pair_data) > 100:
                features_list.append(pair_data[feature_cols].values)
                labels_list.append(pair_data['label'].values)
        
        X = np.vstack(features_list)
        y = np.concatenate(labels_list)
        
        logger.info(f"Engineered features: {X.shape}")
        return X, y
    
    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> pd.Series:
        """Calculate RSI"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        return 100 - (100 / (1 + rs))
    
    def _calculate_macd(self, prices: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[pd.Series, pd.Series]:
        """Calculate MACD"""
        ema_fast = prices.ewm(span=fast).mean()
        ema_slow = prices.ewm(span=slow).mean()
        macd = ema_fast - ema_slow
        macd_signal = macd.ewm(span=signal).mean()
        return macd, macd_signal
    
    def _calculate_bollinger_bands(self, prices: pd.Series, period: int = 20, std_dev: int = 2) -> Tuple[pd.Series, pd.Series]:
        """Calculate Bollinger Bands"""
        sma = prices.rolling(period).mean()
        std = prices.rolling(period).std()
        upper = sma + (std * std_dev)
        lower = sma - (std * std_dev)
        return upper, lower
    
    def _calculate_atr(self, high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
        """Calculate Average True Range"""
        tr1 = high - low
        tr2 = abs(high - close.shift())
        tr3 = abs(low - close.shift())
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        return tr.rolling(period).mean()
    
    def _optimize_hyperparameters(self, X: np.ndarray, y: np.ndarray) -> Dict:
        """Optimize hyperparameters using Optuna"""
        
        def objective(trial):
            # Define search space
            params = {
                'n_estimators': trial.suggest_int('n_estimators', 50, 500),
                'max_depth': trial.suggest_int('max_depth', 5, 30),
                'min_samples_split': trial.suggest_int('min_samples_split', 2, 50),
                'min_samples_leaf': trial.suggest_int('min_samples_leaf', 1, 20),
                'max_features': trial.suggest_categorical('max_features', ['sqrt', 'log2', None])
            }
            
            # Train model with these params
            model = RandomForestClassifier(**params, random_state=42, n_jobs=-1)
            
            # Time series cross-validation
            tscv = TimeSeriesSplit(n_splits=3)
            scores = cross_val_score(model, X, y, cv=tscv, scoring='accuracy', n_jobs=-1)
            
            return scores.mean()
        
        # Create study
        study = optuna.create_study(direction='maximize')
        study.optimize(objective, n_trials=self.config.n_trials, show_progress_bar=True)
        
        logger.info(f"Best trial: {study.best_trial.value:.4f}")
        logger.info(f"Best params: {study.best_params}")
        
        return study.best_params
    
    def _get_default_params(self) -> Dict:
        """Get default hyperparameters"""
        return {
            'n_estimators': self.config.n_estimators,
            'max_depth': self.config.max_depth,
            'min_samples_split': self.config.min_samples_split,
            'random_state': 42,
            'n_jobs': -1
        }
    
    def _train_final_model(self, X: np.ndarray, y: np.ndarray, params: Dict) -> Tuple[object, ModelMetrics]:
        """Train final model with best hyperparameters"""
        start_time = time.time()
        
        # Split data
        split_idx = int(len(X) * (1 - self.config.test_size))
        X_train, X_test = X[:split_idx], X[split_idx:]
        y_train, y_test = y[:split_idx], y[split_idx:]
        
        # Scale features
        scaler = StandardScaler()
        X_train_scaled = scaler.fit_transform(X_train)
        X_test_scaled = scaler.transform(X_test)
        
        # Train model
        if self.config.model_type == 'random_forest':
            model = RandomForestClassifier(**params)
        elif self.config.model_type == 'gradient_boosting':
            model = GradientBoostingClassifier(**params)
        else:
            model = RandomForestClassifier(**params)
        
        model.fit(X_train_scaled, y_train)
        
        # Predictions
        y_pred = model.predict(X_test_scaled)
        y_proba = model.predict_proba(X_test_scaled)
        
        # Calculate metrics
        accuracy = accuracy_score(y_test, y_pred)
        report = classification_report(y_test, y_pred, output_dict=True)
        
        # Feature importance
        if hasattr(model, 'feature_importances_'):
            feature_names = [
                'returns', 'rsi', 'macd', 'macd_signal',
                'bb_upper', 'bb_lower', 'atr', 'volume_ratio',
                'trend', 'momentum'
            ]
            feature_importance = dict(zip(feature_names, model.feature_importances_))
        else:
            feature_importance = {}
        
        # Calculate trading metrics
        win_rate = report.get('1', {}).get('recall', 0) if '1' in report else 0.5
        
        metrics = ModelMetrics(
            accuracy=accuracy,
            precision=report.get('weighted avg', {}).get('precision', 0),
            recall=report.get('weighted avg', {}).get('recall', 0),
            f1_score=report.get('weighted avg', {}).get('f1-score', 0),
            sharpe_ratio=0.0,  # Would need backtest
            max_drawdown=0.0,  # Would need backtest
            win_rate=win_rate,
            profit_factor=0.0,  # Would need backtest
            calibration_error=np.mean(np.abs(y_proba.max(axis=1) - accuracy)),
            training_time=time.time() - start_time,
            feature_importance=feature_importance
        )
        
        # Save scaler with model
        model_package = {
            'model': model,
            'scaler': scaler,
            'config': self.config,
            'metrics': metrics
        }
        
        return model_package, metrics
    
    def _validate_model(self, model_package: Dict, X: np.ndarray, y: np.ndarray) -> Dict:
        """Validate model with additional tests"""
        model = model_package['model']
        scaler = model_package['scaler']
        
        # Cross-validation
        tscv = TimeSeriesSplit(n_splits=5)
        cv_scores = cross_val_score(model, scaler.transform(X), y, cv=tscv)
        
        # Stability test (train on different subsets)
        stability_scores = []
        for i in range(3):
            subset_idx = np.random.choice(len(X), size=int(len(X) * 0.8), replace=False)
            X_subset = X[subset_idx]
            y_subset = y[subset_idx]
            
            model_clone = type(model)(**model.get_params())
            model_clone.fit(scaler.transform(X_subset), y_subset)
            
            score = model_clone.score(scaler.transform(X), y)
            stability_scores.append(score)
        
        return {
            'cv_accuracy_mean': cv_scores.mean(),
            'cv_accuracy_std': cv_scores.std(),
            'stability_mean': np.mean(stability_scores),
            'stability_std': np.std(stability_scores),
            'is_stable': np.std(stability_scores) < 0.05
        }
    
    def _package_for_deployment(self, model_package: Dict, metrics: ModelMetrics, 
                               validation: Dict) -> Dict:
        """Package model for edge deployment on Raspberry Pi"""
        
        model = model_package['model']
        scaler = model_package['scaler']
        
        # Quantization for edge deployment
        if self.config.quantization and self.config.model_type == 'random_forest':
            # Convert to ONNX for efficient inference
            try:
                import skl2onnx
                from skl2onnx import convert_sklearn
                from skl2onnx.common.data_types import FloatTensorType
                
                # Get number of features from model
                n_features = getattr(model, 'n_features_in_', self.config.feature_dim)
                
                # Define input type
                initial_type = [('float_input', FloatTensorType([None, n_features]))]
                
                # Convert
                onnx_model = convert_sklearn(model, initial_types=initial_type)
                
                # Save ONNX model
                onnx_path = self.models_path / f"{self.config.experiment_name}.onnx"
                with open(onnx_path, "wb") as f:
                    f.write(onnx_model.SerializeToString())
                
                logger.info(f"ONNX model saved: {onnx_path}")
                
            except ImportError:
                logger.warning("skl2onnx not available, using pickle format")
                onnx_model = None
            except Exception as e:
                logger.warning(f"ONNX conversion failed: {e}")
                onnx_model = None
        else:
            onnx_model = None
        
        # Create deployment package
        deployment_package = {
            'model': model,
            'scaler': scaler,
            'onnx_model': onnx_model,
            'metrics': asdict(metrics),
            'validation': validation,
            'config': {
                'model_type': self.config.model_type,
                'feature_dim': self.config.feature_dim,
                'lookback_period': self.config.lookback_period
            },
            'feature_names': [
                'returns', 'rsi', 'macd', 'macd_signal',
                'bb_upper', 'bb_lower', 'atr', 'volume_ratio',
                'trend', 'momentum'
            ],
            'created_at': datetime.now().isoformat(),
            'hive_version': '1.0.0'
        }
        
        # Save model with joblib (standard format for sklearn)
        model_path = self.models_path / f"{self.config.experiment_name}_model.pkl"
        joblib.dump(model, model_path)
        logger.info(f"Model saved: {model_path}")
        
        # Save scaler separately
        scaler_path = self.models_path / f"{self.config.experiment_name}_scaler.pkl"
        joblib.dump(scaler, scaler_path)
        logger.info(f"Scaler saved: {scaler_path}")
        
        # Save metrics as JSON
        metrics_path = self.models_path / f"{self.config.experiment_name}_metrics.json"
        with open(metrics_path, 'w') as f:
            json.dump(asdict(metrics), f, indent=2)
        logger.info(f"Metrics saved: {metrics_path}")
        
        # Also save full package for deployment
        package_path = self.models_path / f"{self.config.experiment_name}_package.pkl"
        with open(package_path, 'wb') as f:
            import pickle
            pickle.dump(deployment_package, f)
        logger.info(f"Deployment package created: {package_path}")
        
        return deployment_package
    
    def _save_error_report(self, error: Exception):
        """Save error report for debugging"""
        error_report = {
            'timestamp': datetime.now().isoformat(),
            'experiment': self.config.experiment_name,
            'error_type': type(error).__name__,
            'error_message': str(error),
            'config': asdict(self.config)
        }
        
        error_path = self.experiments_path / f"error_{self.config.experiment_name}_{int(time.time())}.json"
        with open(error_path, 'w') as f:
            json.dump(error_report, f, indent=2)
        
        logger.error(f"Error report saved: {error_path}")


class HIVEDataSource:
    """HIVE-specific data source"""
    
    def __init__(self):
        self.api_endpoint = os.getenv('HIVE_DATA_API', 'https://api.hive.com/v1')
        self.api_key = os.getenv('HIVE_API_KEY')
    
    def fetch(self, start_date: str, pairs: List[str], timeframe: str = '1h') -> pd.DataFrame:
        """Fetch data from HIVE"""
        # Implement HIVE-specific data fetching
        # This would use HIVE's API or S3 buckets
        pass


class HIVEModelRegistry:
    """Model registry for HIVE cloud"""
    
    def __init__(self):
        self.registry_path = Path("registry")
        self.registry_path.mkdir(parents=True, exist_ok=True)
        self.registry_file = self.registry_path / "models.json"
    
    def register(self, experiment_name: str, model_package: Dict, 
                metrics: ModelMetrics, training_time: float) -> str:
        """Register model in HIVE registry"""
        
        # Generate version ID
        version = f"{experiment_name}_v{int(time.time())}"
        
        # Load existing registry
        if self.registry_file.exists():
            with open(self.registry_file, 'r') as f:
                registry = json.load(f)
        else:
            registry = {'models': {}}
        
        # Add new model
        registry['models'][version] = {
            'experiment': experiment_name,
            'created_at': datetime.now().isoformat(),
            'metrics': asdict(metrics),
            'training_time': training_time,
            'status': 'staging',
            'package_path': str(model_package)
        }
        
        # Save registry
        with open(self.registry_file, 'w') as f:
            json.dump(registry, f, indent=2)
        
        logger.info(f"Model registered: {version}")
        return version
    
    def promote_to_production(self, version: str):
        """Promote model to production"""
        with open(self.registry_file, 'r') as f:
            registry = json.load(f)
        
        # Demote current production
        for v, info in registry['models'].items():
            if info['status'] == 'production':
                info['status'] = 'archived'
        
        # Promote new model
        registry['models'][version]['status'] = 'production'
        registry['models'][version]['promoted_at'] = datetime.now().isoformat()
        
        with open(self.registry_file, 'w') as f:
            json.dump(registry, f, indent=2)
        
        logger.info(f"Model promoted to production: {version}")


def create_hive_trainer(experiment_name: str, model_type: str = 'random_forest') -> HIVECloudTrainer:
    """Factory function to create HIVE trainer"""
    config = TrainingConfig(
        experiment_name=experiment_name,
        model_type=model_type,
        hyperparameter_tuning=True,
        n_trials=50
    )
    return HIVECloudTrainer(config)


# Standalone execution
if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(description='HIVE Cloud Training Pipeline')
    parser.add_argument('--experiment', type=str, required=True, help='Experiment name')
    parser.add_argument('--model-type', type=str, default='random_forest', 
                       choices=['random_forest', 'gradient_boosting'])
    parser.add_argument('--trials', type=int, default=50, help='Number of hyperparameter trials')
    
    args = parser.parse_args()
    
    # Create trainer
    config = TrainingConfig(
        experiment_name=args.experiment,
        model_type=args.model_type,
        n_trials=args.trials
    )
    
    trainer = HIVECloudTrainer(config)
    
    # Run pipeline
    model_version = trainer.run_full_pipeline()
    
    print(f"\n{'='*60}")
    print(f"Training Complete: {model_version}")
    print(f"{'='*60}")
