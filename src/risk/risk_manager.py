"""Risk Management Module

Comprehensive risk management with daily loss limits, position controls,
volatility-based stops, and stress testing capabilities.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from enum import Enum
import yaml
from scipy import stats
import warnings

logger = logging.getLogger(__name__)

class RiskLevel(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

class AlertType(Enum):
    DAILY_LOSS_LIMIT = "daily_loss_limit"
    POSITION_LIMIT = "position_limit"
    LEVERAGE_LIMIT = "leverage_limit"
    VOLATILITY_SPIKE = "volatility_spike"
    DRAWDOWN_LIMIT = "drawdown_limit"
    CORRELATION_RISK = "correlation_risk"
    LIQUIDITY_RISK = "liquidity_risk"

@dataclass
class RiskAlert:
    """Risk alert representation"""
    alert_type: AlertType
    level: RiskLevel
    message: str
    timestamp: datetime
    symbol: Optional[str] = None
    current_value: Optional[float] = None
    limit_value: Optional[float] = None
    action_required: bool = False

@dataclass
class PositionRisk:
    """Position-level risk metrics"""
    symbol: str
    position_size: float
    market_value: float
    portfolio_weight: float
    var_1d: float
    var_5d: float
    beta: float
    volatility: float
    liquidity_score: float
    concentration_risk: float

@dataclass
class PortfolioRisk:
    """Portfolio-level risk metrics"""
    total_value: float
    daily_pnl: float
    daily_return: float
    volatility: float
    var_95_1d: float
    var_99_1d: float
    cvar_95_1d: float
    max_drawdown: float
    current_drawdown: float
    leverage: float
    correlation_risk: float
    concentration_risk: float
    liquidity_risk: float

class RiskManager:
    """Comprehensive risk management system"""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.risk_config = self.config['risk']
        
        # Risk limits
        self.max_daily_loss = self.risk_config['max_daily_loss']
        self.max_position_size = self.risk_config['max_position_size']
        self.max_leverage = self.risk_config['max_leverage']
        self.volatility_target = self.risk_config['volatility_target']
        
        # Risk tracking
        self.daily_start_value = None
        self.daily_pnl = 0.0
        self.risk_alerts: List[RiskAlert] = []
        self.position_history: List[Dict] = []
        self.portfolio_history: List[Dict] = []
        
        # Market data for risk calculations
        self.market_data: Dict[str, pd.DataFrame] = {}
        self.correlation_matrix: Optional[pd.DataFrame] = None
        self.beta_estimates: Dict[str, float] = {}
        
        # Emergency controls
        self.kill_switch_active = False
        self.trading_halted = False
        
        logger.info("Risk manager initialized")
    
    def update_market_data(self, data: Dict[str, pd.DataFrame]):
        """Update market data for risk calculations"""
        self.market_data = data
        self._calculate_correlations()
        self._calculate_betas()
    
    def _calculate_correlations(self):
        """Calculate correlation matrix for portfolio"""
        if len(self.market_data) < 2:
            return
        
        try:
            # Get returns for all symbols
            returns_data = {}
            for symbol, df in self.market_data.items():
                if 'Returns' in df.columns and len(df) > 50:
                    returns_data[symbol] = df['Returns'].dropna()
            
            if len(returns_data) < 2:
                return
            
            # Align data and calculate correlations
            returns_df = pd.DataFrame(returns_data).dropna()
            if len(returns_df) > 20:
                self.correlation_matrix = returns_df.corr()
                logger.debug(f"Updated correlation matrix for {len(returns_data)} symbols")
        
        except Exception as e:
            logger.error(f"Failed to calculate correlations: {e}")
    
    def _calculate_betas(self):
        """Calculate beta estimates against benchmark"""
        benchmark_symbol = self.config['market']['benchmark']
        
        if benchmark_symbol not in self.market_data:
            return
        
        benchmark_returns = self.market_data[benchmark_symbol]['Returns'].dropna()
        
        for symbol, df in self.market_data.items():
            if symbol == benchmark_symbol or 'Returns' not in df.columns:
                continue
            
            try:
                symbol_returns = df['Returns'].dropna()
                
                # Align data
                aligned_data = pd.concat([symbol_returns, benchmark_returns], axis=1, join='inner')
                aligned_data.columns = ['symbol', 'benchmark']
                
                if len(aligned_data) > 50:
                    # Calculate beta using linear regression
                    slope, _, r_value, _, _ = stats.linregress(
                        aligned_data['benchmark'], aligned_data['symbol']
                    )
                    self.beta_estimates[symbol] = slope
            
            except Exception as e:
                logger.warning(f"Failed to calculate beta for {symbol}: {e}")
    
    def check_pre_trade_risk(self, order: Dict, portfolio) -> Tuple[bool, List[RiskAlert]]:
        """Check risk before executing trade"""
        alerts = []
        can_trade = True
        
        # Check if kill switch is active
        if self.kill_switch_active:
            alerts.append(RiskAlert(
                alert_type=AlertType.DAILY_LOSS_LIMIT,
                level=RiskLevel.CRITICAL,
                message="Kill switch active - all trading halted",
                timestamp=datetime.now(),
                action_required=True
            ))
            return False, alerts
        
        symbol = order['symbol']
        quantity = order['quantity']
        side = order['side']
        price = order.get('price', 0)
        
        portfolio_value = portfolio.get_total_value()
        
        # Check position size limits
        position_value = abs(quantity * price)
        position_weight = position_value / portfolio_value
        
        if position_weight > self.max_position_size:
            alerts.append(RiskAlert(
                alert_type=AlertType.POSITION_LIMIT,
                level=RiskLevel.HIGH,
                message=f"Position size {position_weight:.2%} exceeds limit {self.max_position_size:.2%}",
                timestamp=datetime.now(),
                symbol=symbol,
                current_value=position_weight,
                limit_value=self.max_position_size,
                action_required=True
            ))
            can_trade = False
        
        # Check leverage limits
        current_positions = portfolio.positions
        total_exposure = sum(abs(pos.market_value) for pos in current_positions.values())
        new_exposure = total_exposure + position_value
        leverage = new_exposure / portfolio_value
        
        if leverage > self.max_leverage:
            alerts.append(RiskAlert(
                alert_type=AlertType.LEVERAGE_LIMIT,
                level=RiskLevel.HIGH,
                message=f"Leverage {leverage:.2f} exceeds limit {self.max_leverage:.2f}",
                timestamp=datetime.now(),
                symbol=symbol,
                current_value=leverage,
                limit_value=self.max_leverage,
                action_required=True
            ))
            can_trade = False
        
        # Check daily loss limits
        if self.daily_start_value is not None:
            current_loss_pct = (portfolio_value - self.daily_start_value) / self.daily_start_value
            if current_loss_pct < -self.max_daily_loss:
                alerts.append(RiskAlert(
                    alert_type=AlertType.DAILY_LOSS_LIMIT,
                    level=RiskLevel.CRITICAL,
                    message=f"Daily loss {current_loss_pct:.2%} exceeds limit {self.max_daily_loss:.2%}",
                    timestamp=datetime.now(),
                    current_value=current_loss_pct,
                    limit_value=-self.max_daily_loss,
                    action_required=True
                ))
                can_trade = False
        
        # Check concentration risk
        concentration_risk = self._calculate_concentration_risk(portfolio, symbol, quantity, price)
        if concentration_risk > 0.4:  # 40% concentration limit
            alerts.append(RiskAlert(
                alert_type=AlertType.CORRELATION_RISK,
                level=RiskLevel.MEDIUM,
                message=f"High concentration risk: {concentration_risk:.2%}",
                timestamp=datetime.now(),
                symbol=symbol,
                current_value=concentration_risk
            ))
        
        return can_trade, alerts
    
    def _calculate_concentration_risk(self, portfolio, new_symbol: str, quantity: float, price: float) -> float:
        """Calculate concentration risk including new position"""
        
        # Get current portfolio weights
        portfolio_value = portfolio.get_total_value()
        weights = {}
        
        for symbol, position in portfolio.positions.items():
            weights[symbol] = abs(position.market_value) / portfolio_value
        
        # Add new position
        new_position_value = abs(quantity * price)
        new_weight = new_position_value / portfolio_value
        
        if new_symbol in weights:
            weights[new_symbol] += new_weight
        else:
            weights[new_symbol] = new_weight
        
        # Calculate Herfindahl-Hirschman Index (HHI)
        hhi = sum(w**2 for w in weights.values())
        
        return hhi
    
    def calculate_portfolio_risk(self, portfolio) -> PortfolioRisk:
        """Calculate comprehensive portfolio risk metrics"""
        
        portfolio_value = portfolio.get_total_value()
        
        # Daily P&L
        if self.daily_start_value is not None:
            daily_pnl = portfolio_value - self.daily_start_value
            daily_return = daily_pnl / self.daily_start_value
        else:
            daily_pnl = 0.0
            daily_return = 0.0
        
        # Portfolio volatility
        if len(portfolio.equity_curve) > 20:
            returns = pd.Series(portfolio.equity_curve).pct_change().dropna()
            volatility = returns.std() * np.sqrt(252)
            
            # VaR calculations
            var_95_1d = returns.quantile(0.05)
            var_99_1d = returns.quantile(0.01)
            cvar_95_1d = returns[returns <= var_95_1d].mean()
            
            # Drawdown
            cumulative = (1 + returns).cumprod()
            running_max = cumulative.expanding().max()
            drawdown = (cumulative - running_max) / running_max
            max_drawdown = drawdown.min()
            current_drawdown = drawdown.iloc[-1]
        else:
            volatility = 0.0
            var_95_1d = var_99_1d = cvar_95_1d = 0.0
            max_drawdown = current_drawdown = 0.0
        
        # Leverage
        total_exposure = sum(abs(pos.market_value) for pos in portfolio.positions.values())
        leverage = total_exposure / portfolio_value if portfolio_value > 0 else 0.0
        
        # Concentration risk
        concentration_risk = self._calculate_concentration_risk(portfolio, "", 0, 0)
        
        # Correlation risk
        correlation_risk = self._calculate_correlation_risk(portfolio)
        
        # Liquidity risk
        liquidity_risk = self._calculate_liquidity_risk(portfolio)
        
        return PortfolioRisk(
            total_value=portfolio_value,
            daily_pnl=daily_pnl,
            daily_return=daily_return,
            volatility=volatility,
            var_95_1d=var_95_1d,
            var_99_1d=var_99_1d,
            cvar_95_1d=cvar_95_1d,
            max_drawdown=max_drawdown,
            current_drawdown=current_drawdown,
            leverage=leverage,
            correlation_risk=correlation_risk,
            concentration_risk=concentration_risk,
            liquidity_risk=liquidity_risk
        )
    
    def _calculate_correlation_risk(self, portfolio) -> float:
        """Calculate portfolio correlation risk"""
        
        if self.correlation_matrix is None or len(portfolio.positions) < 2:
            return 0.0
        
        try:
            # Get portfolio weights
            portfolio_value = portfolio.get_total_value()
            weights = {}
            
            for symbol, position in portfolio.positions.items():
                if symbol in self.correlation_matrix.index:
                    weights[symbol] = position.market_value / portfolio_value
            
            if len(weights) < 2:
                return 0.0
            
            # Calculate weighted average correlation
            total_correlation = 0.0
            total_weight = 0.0
            
            for symbol1, weight1 in weights.items():
                for symbol2, weight2 in weights.items():
                    if symbol1 != symbol2:
                        corr = self.correlation_matrix.loc[symbol1, symbol2]
                        total_correlation += abs(weight1 * weight2 * corr)
                        total_weight += abs(weight1 * weight2)
            
            if total_weight > 0:
                avg_correlation = total_correlation / total_weight
                return avg_correlation
        
        except Exception as e:
            logger.warning(f"Failed to calculate correlation risk: {e}")
        
        return 0.0
    
    def _calculate_liquidity_risk(self, portfolio) -> float:
        """Calculate portfolio liquidity risk"""
        
        # Simple liquidity risk based on position sizes
        # In practice, this would use actual volume data
        
        portfolio_value = portfolio.get_total_value()
        liquidity_risk = 0.0
        
        for symbol, position in portfolio.positions.items():
            position_weight = abs(position.market_value) / portfolio_value
            
            # Assume larger positions have higher liquidity risk
            if position_weight > 0.1:  # 10% threshold
                liquidity_risk += position_weight * 0.5
            elif position_weight > 0.05:  # 5% threshold
                liquidity_risk += position_weight * 0.2
        
        return min(1.0, liquidity_risk)
    
    def calculate_position_risk(self, symbol: str, portfolio) -> Optional[PositionRisk]:
        """Calculate risk metrics for individual position"""
        
        if symbol not in portfolio.positions:
            return None
        
        position = portfolio.positions[symbol]
        portfolio_value = portfolio.get_total_value()
        
        # Basic metrics
        portfolio_weight = abs(position.market_value) / portfolio_value
        
        # Get market data for symbol
        if symbol in self.market_data and 'Returns' in self.market_data[symbol].columns:
            returns = self.market_data[symbol]['Returns'].dropna()
            
            if len(returns) > 20:
                # Volatility
                volatility = returns.std() * np.sqrt(252)
                
                # VaR
                var_1d = returns.quantile(0.05) * abs(position.market_value)
                var_5d = returns.quantile(0.05) * np.sqrt(5) * abs(position.market_value)
            else:
                volatility = 0.20  # Default
                var_1d = var_5d = 0.0
        else:
            volatility = 0.20  # Default
            var_1d = var_5d = 0.0
        
        # Beta
        beta = self.beta_estimates.get(symbol, 1.0)
        
        # Liquidity score (simplified)
        liquidity_score = max(0.1, 1.0 - portfolio_weight)  # Larger positions = lower liquidity
        
        # Concentration risk
        concentration_risk = portfolio_weight
        
        return PositionRisk(
            symbol=symbol,
            position_size=position.quantity,
            market_value=position.market_value,
            portfolio_weight=portfolio_weight,
            var_1d=var_1d,
            var_5d=var_5d,
            beta=beta,
            volatility=volatility,
            liquidity_score=liquidity_score,
            concentration_risk=concentration_risk
        )
    
    def stress_test(self, portfolio, scenarios: Dict[str, float]) -> Dict[str, float]:
        """Perform stress testing on portfolio"""
        
        results = {}
        base_value = portfolio.get_total_value()
        
        for scenario_name, market_shock in scenarios.items():
            portfolio_shock = 0.0
            
            for symbol, position in portfolio.positions.items():
                # Apply beta-adjusted shock
                beta = self.beta_estimates.get(symbol, 1.0)
                position_shock = position.market_value * market_shock * beta
                portfolio_shock += position_shock
            
            stressed_value = base_value + portfolio_shock
            stress_return = (stressed_value - base_value) / base_value
            results[scenario_name] = stress_return
        
        return results
    
    def check_daily_limits(self, portfolio) -> List[RiskAlert]:
        """Check daily risk limits and generate alerts"""
        
        alerts = []
        
        # Set daily start value if not set
        if self.daily_start_value is None:
            self.daily_start_value = portfolio.get_total_value()
            return alerts
        
        current_value = portfolio.get_total_value()
        daily_return = (current_value - self.daily_start_value) / self.daily_start_value
        
        # Check daily loss limit
        if daily_return < -self.max_daily_loss:
            alerts.append(RiskAlert(
                alert_type=AlertType.DAILY_LOSS_LIMIT,
                level=RiskLevel.CRITICAL,
                message=f"Daily loss limit breached: {daily_return:.2%}",
                timestamp=datetime.now(),
                current_value=daily_return,
                limit_value=-self.max_daily_loss,
                action_required=True
            ))
            
            # Activate kill switch
            self.kill_switch_active = True
            logger.critical("KILL SWITCH ACTIVATED - Daily loss limit breached")
        
        # Check for approaching limits
        elif daily_return < -self.max_daily_loss * 0.8:
            alerts.append(RiskAlert(
                alert_type=AlertType.DAILY_LOSS_LIMIT,
                level=RiskLevel.HIGH,
                message=f"Approaching daily loss limit: {daily_return:.2%}",
                timestamp=datetime.now(),
                current_value=daily_return,
                limit_value=-self.max_daily_loss
            ))
        
        return alerts
    
    def reset_daily_limits(self, portfolio):
        """Reset daily limits (call at start of trading day)"""
        self.daily_start_value = portfolio.get_total_value()
        self.daily_pnl = 0.0
        self.kill_switch_active = False
        self.trading_halted = False
        logger.info("Daily risk limits reset")
    
    def get_risk_summary(self, portfolio) -> Dict[str, Any]:
        """Get comprehensive risk summary"""
        
        portfolio_risk = self.calculate_portfolio_risk(portfolio)
        
        # Position risks
        position_risks = {}
        for symbol in portfolio.positions.keys():
            pos_risk = self.calculate_position_risk(symbol, portfolio)
            if pos_risk:
                position_risks[symbol] = pos_risk
        
        # Stress test scenarios
        stress_scenarios = {
            'market_crash_20': -0.20,
            'market_crash_10': -0.10,
            'volatility_spike': -0.05,
            'sector_rotation': -0.03
        }
        stress_results = self.stress_test(portfolio, stress_scenarios)
        
        return {
            'portfolio_risk': portfolio_risk,
            'position_risks': position_risks,
            'stress_test_results': stress_results,
            'active_alerts': len([a for a in self.risk_alerts if a.level in [RiskLevel.HIGH, RiskLevel.CRITICAL]]),
            'kill_switch_active': self.kill_switch_active,
            'trading_halted': self.trading_halted,
            'daily_pnl': portfolio_risk.daily_pnl,
            'daily_return': portfolio_risk.daily_return
        }
    
    def add_alert(self, alert: RiskAlert):
        """Add risk alert"""
        self.risk_alerts.append(alert)
        
        # Log critical alerts
        if alert.level == RiskLevel.CRITICAL:
            logger.critical(f"CRITICAL RISK ALERT: {alert.message}")
        elif alert.level == RiskLevel.HIGH:
            logger.warning(f"HIGH RISK ALERT: {alert.message}")
        
        # Keep only recent alerts
        cutoff_time = datetime.now() - timedelta(hours=24)
        self.risk_alerts = [a for a in self.risk_alerts if a.timestamp > cutoff_time]
    
    def get_active_alerts(self) -> List[RiskAlert]:
        """Get active risk alerts"""
        cutoff_time = datetime.now() - timedelta(hours=1)
        return [a for a in self.risk_alerts if a.timestamp > cutoff_time]