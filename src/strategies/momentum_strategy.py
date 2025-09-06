"""Momentum Trend Following Strategy

A robust momentum strategy focusing on positive expectancy rather than high win rates.
Implements volatility targeting and fractional Kelly position sizing.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
import logging
from abc import ABC, abstractmethod
import yaml
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import classification_report

logger = logging.getLogger(__name__)

@dataclass
class Signal:
    """Trading signal representation"""
    symbol: str
    side: str  # 'buy' or 'sell'
    quantity: float
    confidence: float
    order_type: str = 'market'
    price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None

class BaseStrategy(ABC):
    """Base strategy interface"""
    
    @abstractmethod
    def generate_signals(self, market_data: Dict[str, pd.Series], portfolio) -> List[Dict]:
        """Generate trading signals"""
        pass
    
    @abstractmethod
    def fit(self, data: Dict[str, pd.DataFrame]):
        """Train/fit strategy on historical data"""
        pass

class MomentumStrategy(BaseStrategy):
    """Momentum trend-following strategy with risk management"""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.strategy_config = self.config['strategy']
        self.risk_config = self.config['risk']
        
        # Strategy parameters
        self.lookback_period = self.strategy_config['lookback_period']
        self.signal_threshold = self.strategy_config['signal_threshold']
        self.volatility_target = self.risk_config['volatility_target']
        self.kelly_fraction = self.risk_config['kelly_fraction']
        self.max_position_size = self.risk_config['max_position_size']
        
        # Feature engineering parameters
        self.momentum_periods = [5, 10, 20, 50]
        self.volatility_periods = [10, 20, 50]
        
        # ML model (optional)
        self.use_ml = False
        self.ml_model = None
        self.scaler = StandardScaler()
        self.feature_columns = []
        
        # Strategy state
        self.is_fitted = False
        self.feature_stats = {}
        
        logger.info("Momentum strategy initialized")
    
    def calculate_features(self, data: pd.DataFrame) -> pd.DataFrame:
        """Calculate technical features for strategy"""
        
        df = data.copy()
        
        # Price momentum features
        for period in self.momentum_periods:
            df[f'momentum_{period}'] = df['Close'].pct_change(period)
            df[f'price_ma_{period}'] = df['Close'].rolling(period).mean()
            df[f'price_ratio_{period}'] = df['Close'] / df[f'price_ma_{period}']
        
        # Volume features
        df['volume_ma_20'] = df['Volume'].rolling(20).mean()
        df['volume_ratio'] = df['Volume'] / df['volume_ma_20']
        df['volume_momentum'] = df['Volume'].pct_change(5)
        
        # Volatility features
        for period in self.volatility_periods:
            df[f'volatility_{period}'] = df['Returns'].rolling(period).std() * np.sqrt(252)
            df[f'volatility_rank_{period}'] = df[f'volatility_{period}'].rolling(252).rank(pct=True)
        
        # Technical indicators
        df['rsi_signal'] = (df['RSI'] - 50) / 50  # Normalized RSI
        df['bb_position'] = (df['Close'] - df['BB_Lower']) / (df['BB_Upper'] - df['BB_Lower'])
        
        # Trend strength
        df['trend_strength'] = abs(df['momentum_20'])
        df['trend_consistency'] = df['momentum_5'].rolling(10).apply(
            lambda x: (x > 0).sum() / len(x) if len(x) > 0 else 0.5
        )
        
        # Market regime features
        df['volatility_regime'] = pd.cut(
            df['volatility_20'], 
            bins=3, 
            labels=['low_vol', 'med_vol', 'high_vol']
        )
        df['vol_regime_low'] = (df['volatility_regime'] == 'low_vol').astype(int)
        df['vol_regime_high'] = (df['volatility_regime'] == 'high_vol').astype(int)
        
        # Cross-sectional features (if multiple symbols)
        df['returns_rank'] = df['Returns'].rolling(20).rank(pct=True)
        
        return df
    
    def generate_baseline_signals(self, features: pd.DataFrame) -> pd.Series:
        """Generate signals using rule-based approach"""
        
        signals = pd.Series(0, index=features.index)
        
        # Momentum conditions
        strong_momentum = features['momentum_20'] > self.signal_threshold
        weak_momentum = features['momentum_20'] < -self.signal_threshold
        
        # Trend consistency
        consistent_trend = features['trend_consistency'] > 0.6
        
        # Volume confirmation
        volume_support = features['volume_ratio'] > 1.2
        
        # Volatility filter (avoid high volatility periods)
        vol_filter = features['volatility_rank_20'] < 0.8
        
        # RSI filter (avoid extreme overbought/oversold)
        rsi_filter = abs(features['rsi_signal']) < 0.6
        
        # Buy signals
        buy_condition = (
            strong_momentum & 
            consistent_trend & 
            volume_support & 
            vol_filter & 
            rsi_filter
        )
        
        # Sell signals
        sell_condition = (
            weak_momentum & 
            consistent_trend & 
            volume_support & 
            vol_filter & 
            rsi_filter
        )
        
        signals[buy_condition] = 1
        signals[sell_condition] = -1
        
        return signals
    
    def generate_ml_signals(self, features: pd.DataFrame) -> pd.Series:
        """Generate signals using ML model"""
        
        if not self.use_ml or self.ml_model is None:
            return self.generate_baseline_signals(features)
        
        # Prepare features
        feature_data = features[self.feature_columns].fillna(0)
        
        if len(feature_data) == 0:
            return pd.Series(0, index=features.index)
        
        # Scale features
        try:
            scaled_features = self.scaler.transform(feature_data)
            
            # Predict
            predictions = self.ml_model.predict(scaled_features)
            probabilities = self.ml_model.predict_proba(scaled_features)
            
            # Convert to signals with confidence
            signals = pd.Series(predictions, index=features.index)
            
            # Apply confidence threshold
            max_proba = np.max(probabilities, axis=1)
            low_confidence = max_proba < 0.6
            signals[low_confidence] = 0
            
            return signals
            
        except Exception as e:
            logger.warning(f"ML prediction failed: {e}. Using baseline signals.")
            return self.generate_baseline_signals(features)
    
    def calculate_position_size(self, 
                              signal_strength: float, 
                              current_price: float,
                              volatility: float,
                              portfolio_value: float) -> float:
        """Calculate position size using volatility targeting and Kelly criterion"""
        
        if volatility <= 0 or portfolio_value <= 0:
            return 0
        
        # Volatility targeting
        vol_target_size = (self.volatility_target * portfolio_value) / (volatility * current_price)
        
        # Kelly criterion (simplified)
        # Assume win rate of 45% and avg win/loss ratio of 1.3 (conservative estimates)
        win_rate = 0.45
        win_loss_ratio = 1.3
        kelly_f = (win_rate * win_loss_ratio - (1 - win_rate)) / win_loss_ratio
        kelly_size = kelly_f * self.kelly_fraction * portfolio_value / current_price
        
        # Take minimum of volatility target and Kelly size
        base_size = min(vol_target_size, kelly_size)
        
        # Adjust by signal strength
        adjusted_size = base_size * abs(signal_strength)
        
        # Apply maximum position size limit
        max_size = self.max_position_size * portfolio_value / current_price
        final_size = min(adjusted_size, max_size)
        
        return max(0, final_size)
    
    def calculate_stop_loss_take_profit(self, 
                                      entry_price: float, 
                                      side: str, 
                                      volatility: float) -> tuple:
        """Calculate dynamic stop loss and take profit based on volatility"""
        
        # Base stop loss and take profit percentages
        base_stop_pct = self.risk_config['stop_loss_pct']
        base_profit_pct = self.risk_config['take_profit_pct']
        
        # Adjust based on volatility (higher vol = wider stops)
        vol_multiplier = max(0.5, min(2.0, volatility / 0.20))  # Scale around 20% annual vol
        
        stop_pct = base_stop_pct * vol_multiplier
        profit_pct = base_profit_pct * vol_multiplier
        
        if side == 'buy':
            stop_loss = entry_price * (1 - stop_pct)
            take_profit = entry_price * (1 + profit_pct)
        else:  # sell
            stop_loss = entry_price * (1 + stop_pct)
            take_profit = entry_price * (1 - profit_pct)
        
        return stop_loss, take_profit
    
    def fit(self, data: Dict[str, pd.DataFrame]):
        """Train strategy on historical data"""
        
        logger.info("Fitting momentum strategy...")
        
        # Calculate features for all symbols
        all_features = []
        all_targets = []
        
        for symbol, df in data.items():
            if len(df) < self.lookback_period * 2:
                continue
                
            # Calculate features
            features = self.calculate_features(df)
            
            # Create target (future returns)
            features['future_return'] = features['Returns'].shift(-5)  # 5-day forward return
            features['target'] = 0
            features.loc[features['future_return'] > 0.02, 'target'] = 1  # Buy
            features.loc[features['future_return'] < -0.02, 'target'] = -1  # Sell
            
            # Remove NaN values
            features = features.dropna()
            
            if len(features) < 100:
                continue
            
            all_features.append(features)
            all_targets.extend(features['target'].values)
        
        if not all_features:
            logger.warning("No valid data for training")
            self.is_fitted = True
            return
        
        # Combine all features
        combined_features = pd.concat(all_features, ignore_index=True)
        
        # Select feature columns for ML
        feature_cols = [
            'momentum_5', 'momentum_10', 'momentum_20', 'momentum_50',
            'price_ratio_5', 'price_ratio_10', 'price_ratio_20',
            'volume_ratio', 'volume_momentum',
            'volatility_10', 'volatility_20', 'volatility_rank_20',
            'rsi_signal', 'bb_position',
            'trend_strength', 'trend_consistency',
            'vol_regime_low', 'vol_regime_high',
            'returns_rank'
        ]
        
        # Filter available columns
        self.feature_columns = [col for col in feature_cols if col in combined_features.columns]
        
        if len(self.feature_columns) < 5:
            logger.warning("Insufficient features for ML training. Using baseline strategy only.")
            self.is_fitted = True
            return
        
        # Prepare ML training data
        X = combined_features[self.feature_columns].fillna(0)
        y = combined_features['target']
        
        # Remove neutral targets for classification
        non_neutral = y != 0
        X_filtered = X[non_neutral]
        y_filtered = y[non_neutral]
        
        if len(X_filtered) < 100:
            logger.warning("Insufficient training samples for ML. Using baseline strategy only.")
            self.is_fitted = True
            return
        
        # Train ML model with time series cross-validation
        try:
            # Scale features
            self.scaler.fit(X_filtered)
            X_scaled = self.scaler.transform(X_filtered)
            
            # Train Random Forest
            self.ml_model = RandomForestClassifier(
                n_estimators=100,
                max_depth=10,
                min_samples_split=20,
                min_samples_leaf=10,
                random_state=42,
                class_weight='balanced'
            )
            
            # Time series cross-validation
            tscv = TimeSeriesSplit(n_splits=3)
            cv_scores = []
            
            for train_idx, val_idx in tscv.split(X_scaled):
                X_train, X_val = X_scaled[train_idx], X_scaled[val_idx]
                y_train, y_val = y_filtered.iloc[train_idx], y_filtered.iloc[val_idx]
                
                self.ml_model.fit(X_train, y_train)
                score = self.ml_model.score(X_val, y_val)
                cv_scores.append(score)
            
            avg_cv_score = np.mean(cv_scores)
            logger.info(f"ML model CV score: {avg_cv_score:.3f}")
            
            # Train final model on all data
            self.ml_model.fit(X_scaled, y_filtered)
            
            # Enable ML if performance is reasonable
            if avg_cv_score > 0.52:  # Better than random
                self.use_ml = True
                logger.info("ML model enabled")
            else:
                logger.info("ML model performance insufficient. Using baseline strategy.")
            
            # Feature importance
            if hasattr(self.ml_model, 'feature_importances_'):
                importance_df = pd.DataFrame({
                    'feature': self.feature_columns,
                    'importance': self.ml_model.feature_importances_
                }).sort_values('importance', ascending=False)
                logger.info(f"Top features: {importance_df.head().to_dict('records')}")
        
        except Exception as e:
            logger.error(f"ML training failed: {e}. Using baseline strategy only.")
            self.use_ml = False
        
        self.is_fitted = True
        logger.info("Strategy fitting completed")
    
    def generate_signals(self, market_data: Dict[str, pd.Series], portfolio) -> List[Dict]:
        """Generate trading signals for current market data"""
        
        if not self.is_fitted:
            logger.warning("Strategy not fitted. No signals generated.")
            return []
        
        signals = []
        portfolio_value = portfolio.get_total_value()
        
        for symbol, data in market_data.items():
            try:
                # Get recent data for feature calculation
                # In practice, this would come from a data buffer
                # For now, we'll use the current data point
                
                current_price = data['Close']
                volatility = data.get('Volatility', 0.20)  # Default to 20% if not available
                
                # Simple momentum signal (baseline)
                if 'momentum_20' in data:
                    momentum = data['momentum_20']
                else:
                    # Calculate simple momentum if not available
                    momentum = 0  # Would need historical data
                
                # Generate signal
                if momentum > self.signal_threshold:
                    side = 'buy'
                    signal_strength = min(1.0, momentum / (self.signal_threshold * 2))
                elif momentum < -self.signal_threshold:
                    side = 'sell'
                    signal_strength = min(1.0, abs(momentum) / (self.signal_threshold * 2))
                else:
                    continue  # No signal
                
                # Calculate position size
                position_size = self.calculate_position_size(
                    signal_strength, current_price, volatility, portfolio_value
                )
                
                if position_size < 1:  # Minimum position size
                    continue
                
                # Calculate stop loss and take profit
                stop_loss, take_profit = self.calculate_stop_loss_take_profit(
                    current_price, side, volatility
                )
                
                # Create signal
                signal = {
                    'symbol': symbol,
                    'side': side,
                    'quantity': position_size,
                    'order_type': 'limit',
                    'price': current_price * (0.999 if side == 'buy' else 1.001),  # Small offset
                    'stop_loss': stop_loss,
                    'take_profit': take_profit,
                    'confidence': signal_strength
                }
                
                signals.append(signal)
                
            except Exception as e:
                logger.error(f"Error generating signal for {symbol}: {e}")
                continue
        
        return signals
    
    def get_strategy_stats(self) -> Dict[str, Any]:
        """Get strategy statistics and parameters"""
        
        return {
            'strategy_type': 'momentum_trend_following',
            'lookback_period': self.lookback_period,
            'signal_threshold': self.signal_threshold,
            'volatility_target': self.volatility_target,
            'kelly_fraction': self.kelly_fraction,
            'max_position_size': self.max_position_size,
            'use_ml': self.use_ml,
            'is_fitted': self.is_fitted,
            'feature_count': len(self.feature_columns) if self.feature_columns else 0
        }