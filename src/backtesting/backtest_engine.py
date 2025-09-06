"""Backtesting Engine

Event-driven backtesting with realistic order execution, slippage, and fees.
Supports walk-forward validation and purged K-fold cross-validation.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
import logging
from abc import ABC, abstractmethod
import yaml
from pathlib import Path

logger = logging.getLogger(__name__)

class OrderType(Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    IOC = "ioc"  # Immediate or Cancel

class OrderSide(Enum):
    BUY = "buy"
    SELL = "sell"

class OrderStatus(Enum):
    PENDING = "pending"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"

@dataclass
class Order:
    """Order representation"""
    symbol: str
    side: OrderSide
    quantity: float
    order_type: OrderType
    price: Optional[float] = None
    stop_price: Optional[float] = None
    timestamp: Optional[datetime] = None
    order_id: str = field(default_factory=lambda: str(np.random.randint(1000000, 9999999)))
    status: OrderStatus = OrderStatus.PENDING
    filled_price: Optional[float] = None
    filled_quantity: float = 0.0
    commission: float = 0.0
    slippage: float = 0.0

@dataclass
class Position:
    """Position representation"""
    symbol: str
    quantity: float = 0.0
    avg_price: float = 0.0
    market_value: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0

@dataclass
class PerformanceMetrics:
    """Comprehensive performance metrics"""
    total_return: float = 0.0
    annual_return: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_duration: int = 0
    profit_factor: float = 0.0
    win_rate: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    calmar_ratio: float = 0.0
    var_95: float = 0.0
    cvar_95: float = 0.0
    skewness: float = 0.0
    kurtosis: float = 0.0

class ExecutionEngine:
    """Realistic order execution with slippage and latency"""
    
    def __init__(self, config: Dict):
        self.config = config
        self.commission_rate = config['backtest']['commission']
        self.slippage_rate = config['backtest']['slippage']
        self.latency_ms = config['execution'].get('latency_ms', 100)
        
    def execute_order(self, order: Order, market_data: pd.Series) -> Order:
        """Execute order with realistic slippage and fees"""
        
        if order.status != OrderStatus.PENDING:
            return order
        
        current_price = market_data['Close']
        bid_price = current_price * (1 - self.slippage_rate)
        ask_price = current_price * (1 + self.slippage_rate)
        
        # Determine execution price based on order type
        if order.order_type == OrderType.MARKET:
            execution_price = ask_price if order.side == OrderSide.BUY else bid_price
            order.status = OrderStatus.FILLED
            
        elif order.order_type == OrderType.LIMIT:
            if order.side == OrderSide.BUY and current_price <= order.price:
                execution_price = min(order.price, ask_price)
                order.status = OrderStatus.FILLED
            elif order.side == OrderSide.SELL and current_price >= order.price:
                execution_price = max(order.price, bid_price)
                order.status = OrderStatus.FILLED
            else:
                return order  # Order not filled
                
        elif order.order_type == OrderType.IOC:
            # Immediate or Cancel - fill at market or cancel
            if order.side == OrderSide.BUY:
                execution_price = ask_price
            else:
                execution_price = bid_price
            order.status = OrderStatus.FILLED
            
        else:
            order.status = OrderStatus.REJECTED
            return order
        
        # Calculate slippage and commission
        if order.status == OrderStatus.FILLED:
            order.filled_price = execution_price
            order.filled_quantity = order.quantity
            order.commission = abs(order.quantity * execution_price * self.commission_rate)
            
            # Calculate slippage cost
            if order.order_type == OrderType.MARKET:
                slippage_cost = abs(execution_price - current_price) * order.quantity
                order.slippage = slippage_cost
        
        return order

class Portfolio:
    """Portfolio management with position tracking"""
    
    def __init__(self, initial_capital: float):
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.positions: Dict[str, Position] = {}
        self.orders: List[Order] = []
        self.trades: List[Dict] = []
        self.equity_curve: List[float] = [initial_capital]
        self.timestamps: List[datetime] = []
        
    def add_order(self, order: Order):
        """Add order to portfolio"""
        self.orders.append(order)
        
    def update_position(self, order: Order):
        """Update position based on filled order"""
        if order.status != OrderStatus.FILLED:
            return
            
        symbol = order.symbol
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol)
            
        position = self.positions[symbol]
        
        if order.side == OrderSide.BUY:
            # Calculate new average price
            total_cost = (position.quantity * position.avg_price + 
                         order.filled_quantity * order.filled_price)
            total_quantity = position.quantity + order.filled_quantity
            
            if total_quantity > 0:
                position.avg_price = total_cost / total_quantity
            position.quantity = total_quantity
            
            # Update cash
            self.cash -= (order.filled_quantity * order.filled_price + order.commission)
            
        else:  # SELL
            # Calculate realized PnL
            realized_pnl = ((order.filled_price - position.avg_price) * 
                           order.filled_quantity - order.commission)
            position.realized_pnl += realized_pnl
            position.quantity -= order.filled_quantity
            
            # Update cash
            self.cash += (order.filled_quantity * order.filled_price - order.commission)
            
            # Record trade
            self.trades.append({
                'symbol': symbol,
                'quantity': order.filled_quantity,
                'entry_price': position.avg_price,
                'exit_price': order.filled_price,
                'pnl': realized_pnl,
                'timestamp': order.timestamp
            })
            
            # Remove position if quantity is zero
            if abs(position.quantity) < 1e-8:
                del self.positions[symbol]
    
    def update_market_values(self, market_data: Dict[str, pd.Series]):
        """Update portfolio market values"""
        total_value = self.cash
        
        for symbol, position in self.positions.items():
            if symbol in market_data:
                current_price = market_data[symbol]['Close']
                position.market_value = position.quantity * current_price
                position.unrealized_pnl = ((current_price - position.avg_price) * 
                                         position.quantity)
                total_value += position.market_value
        
        self.equity_curve.append(total_value)
        
    def get_total_value(self) -> float:
        """Get total portfolio value"""
        return self.equity_curve[-1] if self.equity_curve else self.initial_capital

class BacktestEngine:
    """Event-driven backtesting engine"""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
            
        self.backtest_config = self.config['backtest']
        self.execution_engine = ExecutionEngine(self.config)
        
    def run_backtest(self, 
                    strategy, 
                    data: Dict[str, pd.DataFrame],
                    start_date: str = None,
                    end_date: str = None) -> Tuple[Portfolio, PerformanceMetrics]:
        """Run backtest with event-driven simulation"""
        
        start_date = start_date or self.backtest_config['start_date']
        end_date = end_date or self.backtest_config['end_date']
        initial_capital = self.backtest_config['initial_capital']
        
        # Initialize portfolio
        portfolio = Portfolio(initial_capital)
        
        # Get all trading dates
        all_dates = set()
        for df in data.values():
            all_dates.update(df.index)
        trading_dates = sorted([d for d in all_dates if start_date <= d.strftime('%Y-%m-%d') <= end_date])
        
        logger.info(f"Running backtest from {start_date} to {end_date} ({len(trading_dates)} days)")
        
        # Event-driven simulation
        for current_date in trading_dates:
            portfolio.timestamps.append(current_date)
            
            # Get current market data
            current_data = {}
            for symbol, df in data.items():
                if current_date in df.index:
                    current_data[symbol] = df.loc[current_date]
            
            if not current_data:
                continue
                
            # Execute pending orders
            for order in portfolio.orders:
                if order.status == OrderStatus.PENDING and order.symbol in current_data:
                    executed_order = self.execution_engine.execute_order(
                        order, current_data[order.symbol]
                    )
                    if executed_order.status == OrderStatus.FILLED:
                        portfolio.update_position(executed_order)
            
            # Generate signals from strategy
            signals = strategy.generate_signals(current_data, portfolio)
            
            # Process signals into orders
            for signal in signals:
                order = Order(
                    symbol=signal['symbol'],
                    side=OrderSide(signal['side']),
                    quantity=signal['quantity'],
                    order_type=OrderType(signal.get('order_type', 'market')),
                    price=signal.get('price'),
                    timestamp=current_date
                )
                portfolio.add_order(order)
            
            # Update portfolio market values
            portfolio.update_market_values(current_data)
        
        # Calculate performance metrics
        metrics = self._calculate_performance_metrics(portfolio)
        
        return portfolio, metrics
    
    def _calculate_performance_metrics(self, portfolio: Portfolio) -> PerformanceMetrics:
        """Calculate comprehensive performance metrics"""
        
        if len(portfolio.equity_curve) < 2:
            return PerformanceMetrics()
        
        equity_series = pd.Series(portfolio.equity_curve)
        returns = equity_series.pct_change().dropna()
        
        # Basic metrics
        total_return = (equity_series.iloc[-1] / equity_series.iloc[0]) - 1
        trading_days = len(returns)
        annual_return = (1 + total_return) ** (252 / trading_days) - 1
        
        # Risk metrics
        volatility = returns.std() * np.sqrt(252)
        sharpe_ratio = annual_return / volatility if volatility > 0 else 0
        
        # Downside deviation for Sortino ratio
        downside_returns = returns[returns < 0]
        downside_deviation = downside_returns.std() * np.sqrt(252)
        sortino_ratio = annual_return / downside_deviation if downside_deviation > 0 else 0
        
        # Drawdown analysis
        cumulative = (1 + returns).cumprod()
        running_max = cumulative.expanding().max()
        drawdown = (cumulative - running_max) / running_max
        max_drawdown = drawdown.min()
        
        # Drawdown duration
        drawdown_duration = 0
        current_duration = 0
        for dd in drawdown:
            if dd < 0:
                current_duration += 1
                drawdown_duration = max(drawdown_duration, current_duration)
            else:
                current_duration = 0
        
        # Trade analysis
        trades_df = pd.DataFrame(portfolio.trades)
        total_trades = len(trades_df)
        
        if total_trades > 0:
            winning_trades = len(trades_df[trades_df['pnl'] > 0])
            losing_trades = len(trades_df[trades_df['pnl'] < 0])
            win_rate = winning_trades / total_trades
            
            wins = trades_df[trades_df['pnl'] > 0]['pnl']
            losses = trades_df[trades_df['pnl'] < 0]['pnl']
            
            avg_win = wins.mean() if len(wins) > 0 else 0
            avg_loss = losses.mean() if len(losses) > 0 else 0
            
            gross_profit = wins.sum() if len(wins) > 0 else 0
            gross_loss = abs(losses.sum()) if len(losses) > 0 else 0
            profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
        else:
            winning_trades = losing_trades = 0
            win_rate = avg_win = avg_loss = profit_factor = 0
        
        # Additional risk metrics
        calmar_ratio = annual_return / abs(max_drawdown) if max_drawdown < 0 else 0
        var_95 = returns.quantile(0.05)
        cvar_95 = returns[returns <= var_95].mean()
        skewness = returns.skew()
        kurtosis = returns.kurtosis()
        
        return PerformanceMetrics(
            total_return=total_return,
            annual_return=annual_return,
            sharpe_ratio=sharpe_ratio,
            sortino_ratio=sortino_ratio,
            max_drawdown=max_drawdown,
            max_drawdown_duration=drawdown_duration,
            profit_factor=profit_factor,
            win_rate=win_rate,
            avg_win=avg_win,
            avg_loss=avg_loss,
            total_trades=total_trades,
            winning_trades=winning_trades,
            losing_trades=losing_trades,
            calmar_ratio=calmar_ratio,
            var_95=var_95,
            cvar_95=cvar_95,
            skewness=skewness,
            kurtosis=kurtosis
        )
    
    def walk_forward_analysis(self, 
                             strategy, 
                             data: Dict[str, pd.DataFrame],
                             train_periods: int = 252,
                             test_periods: int = 63) -> List[PerformanceMetrics]:
        """Perform walk-forward analysis"""
        
        results = []
        
        # Get all dates
        all_dates = set()
        for df in data.values():
            all_dates.update(df.index)
        all_dates = sorted(all_dates)
        
        # Walk forward
        start_idx = 0
        while start_idx + train_periods + test_periods <= len(all_dates):
            
            # Define train and test periods
            train_start = all_dates[start_idx]
            train_end = all_dates[start_idx + train_periods - 1]
            test_start = all_dates[start_idx + train_periods]
            test_end = all_dates[start_idx + train_periods + test_periods - 1]
            
            logger.info(f"Walk-forward: Train {train_start.date()} to {train_end.date()}, "
                       f"Test {test_start.date()} to {test_end.date()}")
            
            # Train strategy on training data
            train_data = {}
            for symbol, df in data.items():
                train_data[symbol] = df[(df.index >= train_start) & (df.index <= train_end)]
            
            strategy.fit(train_data)
            
            # Test on out-of-sample data
            test_data = {}
            for symbol, df in data.items():
                test_data[symbol] = df[(df.index >= test_start) & (df.index <= test_end)]
            
            _, metrics = self.run_backtest(
                strategy, 
                test_data,
                test_start.strftime('%Y-%m-%d'),
                test_end.strftime('%Y-%m-%d')
            )
            
            results.append(metrics)
            
            # Move forward
            start_idx += test_periods
        
        return results
    
    def purged_kfold_cv(self, 
                       strategy, 
                       data: Dict[str, pd.DataFrame],
                       n_splits: int = 5,
                       purge_days: int = 2) -> List[PerformanceMetrics]:
        """Purged K-Fold Cross Validation to prevent lookahead bias"""
        
        results = []
        
        # Get all dates
        all_dates = set()
        for df in data.values():
            all_dates.update(df.index)
        all_dates = sorted(all_dates)
        
        # Create purged splits
        fold_size = len(all_dates) // n_splits
        
        for fold in range(n_splits):
            # Test fold
            test_start_idx = fold * fold_size
            test_end_idx = min((fold + 1) * fold_size, len(all_dates))
            
            # Purge periods around test set
            purge_start_idx = max(0, test_start_idx - purge_days)
            purge_end_idx = min(len(all_dates), test_end_idx + purge_days)
            
            # Training indices (excluding test and purge periods)
            train_indices = (list(range(0, purge_start_idx)) + 
                           list(range(purge_end_idx, len(all_dates))))
            
            if len(train_indices) < 100:  # Minimum training size
                continue
                
            logger.info(f"Purged K-Fold {fold + 1}/{n_splits}: "
                       f"Train {len(train_indices)} days, Test {test_end_idx - test_start_idx} days")
            
            # Create train and test data
            train_dates = [all_dates[i] for i in train_indices]
            test_dates = all_dates[test_start_idx:test_end_idx]
            
            train_data = {}
            test_data = {}
            
            for symbol, df in data.items():
                train_data[symbol] = df[df.index.isin(train_dates)]
                test_data[symbol] = df[df.index.isin(test_dates)]
            
            # Train and test
            strategy.fit(train_data)
            
            _, metrics = self.run_backtest(
                strategy,
                test_data,
                test_dates[0].strftime('%Y-%m-%d'),
                test_dates[-1].strftime('%Y-%m-%d')
            )
            
            results.append(metrics)
        
        return results