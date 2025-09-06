"""Main Trading Bot

Orchestrates all components: data pipeline, strategy, risk management, and execution.
Implements the main trading loop with proper error handling and monitoring.
"""

import asyncio
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import logging
from pathlib import Path
import yaml
import signal
import sys
from dataclasses import dataclass
import json

# Import our modules
from data.data_pipeline import DataPipeline
from strategies.momentum_strategy import MomentumStrategy
from risk.risk_manager import RiskManager
from execution.execution_engine import ExecutionEngine, Order, OrderType, OrderSide
from backtesting.backtest_engine import BacktestEngine, Portfolio

logger = logging.getLogger(__name__)

@dataclass
class TradingState:
    """Trading bot state"""
    is_running: bool = False
    is_trading_hours: bool = False
    last_data_update: Optional[datetime] = None
    last_signal_generation: Optional[datetime] = None
    last_risk_check: Optional[datetime] = None
    portfolio_value: float = 0.0
    daily_pnl: float = 0.0
    active_positions: int = 0
    active_orders: int = 0
    error_count: int = 0
    last_error: Optional[str] = None

class TradingBot:
    """Main trading bot orchestrator"""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        # Load configuration
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        # Initialize components
        self.data_pipeline = DataPipeline(config_path)
        self.strategy = MomentumStrategy(config_path)
        self.risk_manager = RiskManager(config_path)
        self.execution_engine = ExecutionEngine(config_path)
        self.backtest_engine = BacktestEngine(config_path)
        
        # Trading configuration
        self.market_config = self.config['market']
        self.strategy_config = self.config['strategy']
        self.symbols = self.market_config['universe']
        self.rebalance_frequency = self.strategy_config['rebalance_frequency']
        
        # State management
        self.state = TradingState()
        self.portfolio = Portfolio(self.config['backtest']['initial_capital'])
        self.shutdown_requested = False
        
        # Performance tracking
        self.performance_history: List[Dict] = []
        self.trade_log: List[Dict] = []
        
        # Setup logging
        self._setup_logging()
        
        # Setup signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        
        logger.info("Trading bot initialized")
        logger.warning("IMPORTANT: A 90% win rate is unrealistic. This bot focuses on positive expectancy and risk-adjusted returns.")
    
    def _setup_logging(self):
        """Setup logging configuration"""
        log_config = self.config.get('logging', {})
        
        # Create logs directory
        log_path = Path(log_config.get('file_path', './logs/trading_bot.log'))
        log_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Configure logging
        logging.basicConfig(
            level=getattr(logging, log_config.get('level', 'INFO')),
            format=log_config.get('format', '%(asctime)s | %(levelname)s | %(name)s | %(message)s'),
            handlers=[
                logging.FileHandler(log_path),
                logging.StreamHandler(sys.stdout)
            ]
        )
    
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals"""
        logger.info(f"Received signal {signum}. Initiating graceful shutdown...")
        self.shutdown_requested = True
    
    async def initialize(self):
        """Initialize trading bot components"""
        logger.info("Initializing trading bot...")
        
        try:
            # Load historical data for strategy training
            logger.info("Loading historical data...")
            historical_data = self.data_pipeline.fetch_market_data(
                self.symbols,
                self.config['backtest']['start_date'],
                datetime.now().strftime('%Y-%m-%d')
            )
            
            if not historical_data:
                raise Exception("Failed to load historical data")
            
            # Update risk manager with market data
            self.risk_manager.update_market_data(historical_data)
            
            # Train strategy
            logger.info("Training strategy...")
            self.strategy.fit(historical_data)
            
            # Run backtest for validation
            logger.info("Running strategy validation backtest...")
            backtest_portfolio, metrics = self.backtest_engine.run_backtest(
                self.strategy, historical_data
            )
            
            logger.info(f"Backtest results: Sharpe={metrics.sharpe_ratio:.2f}, "
                       f"Max DD={metrics.max_drawdown:.2%}, Win Rate={metrics.win_rate:.2%}")
            
            # Initialize portfolio with current positions
            await self._sync_portfolio()
            
            # Reset daily limits
            self.risk_manager.reset_daily_limits(self.portfolio)
            
            self.state.is_running = True
            logger.info("Trading bot initialization completed")
            
        except Exception as e:
            logger.error(f"Failed to initialize trading bot: {e}")
            raise
    
    async def _sync_portfolio(self):
        """Sync portfolio with broker positions"""
        try:
            broker_positions = await self.execution_engine.get_positions()
            account_info = await self.execution_engine.get_account_info()
            
            # Update portfolio cash
            self.portfolio.cash = account_info.get('cash', self.portfolio.initial_capital)
            
            # Update positions
            for broker_pos in broker_positions:
                if broker_pos.symbol in self.portfolio.positions:
                    position = self.portfolio.positions[broker_pos.symbol]
                    position.quantity = broker_pos.quantity
                    position.avg_price = broker_pos.avg_price
                    position.market_value = broker_pos.market_value
                    position.unrealized_pnl = broker_pos.unrealized_pnl
            
            self.state.portfolio_value = self.portfolio.get_total_value()
            logger.info(f"Portfolio synced: Value=${self.state.portfolio_value:,.2f}")
            
        except Exception as e:
            logger.error(f"Failed to sync portfolio: {e}")
    
    def _is_trading_hours(self) -> bool:
        """Check if current time is within trading hours"""
        now = datetime.now()
        
        # Simple check - extend for timezone handling
        trading_start = now.replace(hour=9, minute=30, second=0, microsecond=0)
        trading_end = now.replace(hour=16, minute=0, second=0, microsecond=0)
        
        # Check if it's a weekday
        is_weekday = now.weekday() < 5
        
        return is_weekday and trading_start <= now <= trading_end
    
    async def _update_market_data(self):
        """Update market data"""
        try:
            # Update with recent data
            updated_data = self.data_pipeline.update_data(self.symbols, days_back=2)
            
            if updated_data:
                self.risk_manager.update_market_data(updated_data)
                self.state.last_data_update = datetime.now()
                logger.debug(f"Market data updated for {len(updated_data)} symbols")
            
        except Exception as e:
            logger.error(f"Failed to update market data: {e}")
            self.state.error_count += 1
            self.state.last_error = str(e)
    
    async def _generate_signals(self):
        """Generate trading signals"""
        try:
            # Get current market data
            current_data = {}
            for symbol in self.symbols:
                try:
                    df = self.data_pipeline.load_data(symbol)
                    if not df.empty:
                        current_data[symbol] = df.iloc[-1]  # Latest data point
                except Exception as e:
                    logger.warning(f"Failed to load data for {symbol}: {e}")
                    continue
            
            if not current_data:
                logger.warning("No current market data available for signal generation")
                return
            
            # Generate signals
            signals = self.strategy.generate_signals(current_data, self.portfolio)
            
            if signals:
                logger.info(f"Generated {len(signals)} trading signals")
                await self._process_signals(signals)
            
            self.state.last_signal_generation = datetime.now()
            
        except Exception as e:
            logger.error(f"Failed to generate signals: {e}")
            self.state.error_count += 1
            self.state.last_error = str(e)
    
    async def _process_signals(self, signals: List[Dict]):
        """Process trading signals through risk management and execution"""
        for signal in signals:
            try:
                # Create order from signal
                order = Order(
                    symbol=signal['symbol'],
                    side=OrderSide(signal['side']),
                    quantity=signal['quantity'],
                    order_type=OrderType(signal.get('order_type', 'market')),
                    price=signal.get('price')
                )
                
                # Risk check
                can_trade, risk_alerts = self.risk_manager.check_pre_trade_risk(
                    signal, self.portfolio
                )
                
                # Log risk alerts
                for alert in risk_alerts:
                    self.risk_manager.add_alert(alert)
                    if alert.action_required:
                        logger.warning(f"Risk alert: {alert.message}")
                
                # Execute order if risk checks pass
                if can_trade:
                    success = await self.execution_engine.submit_order(order)
                    if success:
                        logger.info(f"Order submitted: {order.symbol} {order.side.value} {order.quantity}")
                        
                        # Log trade
                        self.trade_log.append({
                            'timestamp': datetime.now(),
                            'symbol': order.symbol,
                            'side': order.side.value,
                            'quantity': order.quantity,
                            'order_type': order.order_type.value,
                            'price': order.price,
                            'confidence': signal.get('confidence', 0)
                        })
                    else:
                        logger.error(f"Failed to submit order: {order.symbol}")
                else:
                    logger.info(f"Order blocked by risk management: {order.symbol}")
                    
            except Exception as e:
                logger.error(f"Failed to process signal: {e}")
                continue
    
    async def _update_orders_and_positions(self):
        """Update order statuses and portfolio positions"""
        try:
            # Update order statuses
            await self.execution_engine.update_order_statuses()
            
            # Sync portfolio with broker
            await self._sync_portfolio()
            
            # Update state
            self.state.active_orders = len(self.execution_engine.active_orders)
            self.state.active_positions = len(self.portfolio.positions)
            
        except Exception as e:
            logger.error(f"Failed to update orders and positions: {e}")
            self.state.error_count += 1
    
    async def _perform_risk_checks(self):
        """Perform comprehensive risk checks"""
        try:
            # Check daily limits
            daily_alerts = self.risk_manager.check_daily_limits(self.portfolio)
            for alert in daily_alerts:
                self.risk_manager.add_alert(alert)
                
                if alert.action_required:
                    logger.critical(f"CRITICAL RISK ALERT: {alert.message}")
                    
                    # Emergency actions
                    if alert.alert_type.value == 'daily_loss_limit':
                        await self.execution_engine.emergency_cancel_all()
                        logger.critical("All orders cancelled due to daily loss limit")
            
            # Calculate portfolio risk
            portfolio_risk = self.risk_manager.calculate_portfolio_risk(self.portfolio)
            
            # Update daily P&L
            self.state.daily_pnl = portfolio_risk.daily_pnl
            
            self.state.last_risk_check = datetime.now()
            
        except Exception as e:
            logger.error(f"Failed to perform risk checks: {e}")
            self.state.error_count += 1
    
    async def _log_performance(self):
        """Log performance metrics"""
        try:
            # Get risk summary
            risk_summary = self.risk_manager.get_risk_summary(self.portfolio)
            
            # Get execution summary
            execution_summary = self.execution_engine.get_execution_summary()
            
            # Create performance record
            performance_record = {
                'timestamp': datetime.now(),
                'portfolio_value': self.state.portfolio_value,
                'daily_pnl': self.state.daily_pnl,
                'daily_return': risk_summary['daily_return'],
                'active_positions': self.state.active_positions,
                'active_orders': self.state.active_orders,
                'risk_alerts': risk_summary['active_alerts'],
                'connection_status': execution_summary['connection_status'],
                'error_count': self.state.error_count
            }
            
            self.performance_history.append(performance_record)
            
            # Keep only recent history
            if len(self.performance_history) > 1000:
                self.performance_history = self.performance_history[-1000:]
            
            # Log summary
            logger.info(
                f"Performance: Portfolio=${self.state.portfolio_value:,.2f}, "
                f"Daily P&L=${self.state.daily_pnl:,.2f}, "
                f"Positions={self.state.active_positions}, "
                f"Orders={self.state.active_orders}"
            )
            
        except Exception as e:
            logger.error(f"Failed to log performance: {e}")
    
    async def _trading_loop(self):
        """Main trading loop"""
        logger.info("Starting trading loop")
        
        loop_count = 0
        
        while self.state.is_running and not self.shutdown_requested:
            try:
                loop_start = datetime.now()
                loop_count += 1
                
                # Check if in trading hours
                self.state.is_trading_hours = self._is_trading_hours()
                
                # Update market data (always)
                await self._update_market_data()
                
                # Update orders and positions (always)
                await self._update_orders_and_positions()
                
                # Perform risk checks (always)
                await self._perform_risk_checks()
                
                # Generate signals only during trading hours
                if self.state.is_trading_hours:
                    # Check if it's time to rebalance
                    should_rebalance = (
                        self.state.last_signal_generation is None or
                        datetime.now() - self.state.last_signal_generation > timedelta(hours=1)
                    )
                    
                    if should_rebalance:
                        await self._generate_signals()
                
                # Log performance every 10 loops
                if loop_count % 10 == 0:
                    await self._log_performance()
                
                # Monitor connection
                await self.execution_engine.monitor_connection()
                
                # Calculate loop time and sleep
                loop_time = (datetime.now() - loop_start).total_seconds()
                sleep_time = max(0, 60 - loop_time)  # 1-minute loop
                
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
                
            except Exception as e:
                logger.error(f"Error in trading loop: {e}")
                self.state.error_count += 1
                self.state.last_error = str(e)
                
                # Sleep before retrying
                await asyncio.sleep(30)
        
        logger.info("Trading loop stopped")
    
    async def run(self):
        """Run the trading bot"""
        try:
            # Initialize
            await self.initialize()
            
            # Start trading loop
            await self._trading_loop()
            
        except Exception as e:
            logger.error(f"Trading bot error: {e}")
            raise
        finally:
            await self.shutdown()
    
    async def shutdown(self):
        """Graceful shutdown"""
        logger.info("Shutting down trading bot...")
        
        try:
            # Cancel all active orders
            if self.execution_engine.active_orders:
                logger.info("Cancelling all active orders...")
                await self.execution_engine.emergency_cancel_all()
            
            # Save performance data
            await self._save_performance_data()
            
            # Final risk summary
            risk_summary = self.risk_manager.get_risk_summary(self.portfolio)
            logger.info(f"Final portfolio value: ${self.state.portfolio_value:,.2f}")
            logger.info(f"Final daily P&L: ${self.state.daily_pnl:,.2f}")
            
            self.state.is_running = False
            logger.info("Trading bot shutdown completed")
            
        except Exception as e:
            logger.error(f"Error during shutdown: {e}")
    
    async def _save_performance_data(self):
        """Save performance data to files"""
        try:
            # Create data directory
            data_dir = Path('./data/performance')
            data_dir.mkdir(parents=True, exist_ok=True)
            
            # Save performance history
            if self.performance_history:
                perf_df = pd.DataFrame(self.performance_history)
                perf_file = data_dir / f"performance_{datetime.now().strftime('%Y%m%d')}.csv"
                perf_df.to_csv(perf_file, index=False)
                logger.info(f"Performance data saved to {perf_file}")
            
            # Save trade log
            if self.trade_log:
                trade_df = pd.DataFrame(self.trade_log)
                trade_file = data_dir / f"trades_{datetime.now().strftime('%Y%m%d')}.csv"
                trade_df.to_csv(trade_file, index=False)
                logger.info(f"Trade log saved to {trade_file}")
            
        except Exception as e:
            logger.error(f"Failed to save performance data: {e}")
    
    def get_status(self) -> Dict[str, Any]:
        """Get current bot status"""
        return {
            'is_running': self.state.is_running,
            'is_trading_hours': self.state.is_trading_hours,
            'portfolio_value': self.state.portfolio_value,
            'daily_pnl': self.state.daily_pnl,
            'active_positions': self.state.active_positions,
            'active_orders': self.state.active_orders,
            'error_count': self.state.error_count,
            'last_error': self.state.last_error,
            'last_data_update': self.state.last_data_update,
            'last_signal_generation': self.state.last_signal_generation,
            'last_risk_check': self.state.last_risk_check,
            'kill_switch_active': self.risk_manager.kill_switch_active
        }

# CLI interface
async def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Trading Bot')
    parser.add_argument('--config', default='config/config.yaml', help='Configuration file path')
    parser.add_argument('--backtest', action='store_true', help='Run backtest only')
    parser.add_argument('--paper', action='store_true', help='Force paper trading mode')
    
    args = parser.parse_args()
    
    if args.backtest:
        # Run backtest only
        from backtesting.backtest_engine import BacktestEngine
        from data.data_pipeline import DataPipeline
        from strategies.momentum_strategy import MomentumStrategy
        
        data_pipeline = DataPipeline(args.config)
        strategy = MomentumStrategy(args.config)
        backtest_engine = BacktestEngine(args.config)
        
        # Load data
        with open(args.config, 'r') as f:
            config = yaml.safe_load(f)
        
        symbols = config['market']['universe']
        data = data_pipeline.fetch_market_data(
            symbols,
            config['backtest']['start_date'],
            config['backtest']['end_date']
        )
        
        # Train strategy
        strategy.fit(data)
        
        # Run backtest
        portfolio, metrics = backtest_engine.run_backtest(strategy, data)
        
        # Print results
        print("\n=== BACKTEST RESULTS ===")
        print(f"Total Return: {metrics.total_return:.2%}")
        print(f"Annual Return: {metrics.annual_return:.2%}")
        print(f"Sharpe Ratio: {metrics.sharpe_ratio:.2f}")
        print(f"Sortino Ratio: {metrics.sortino_ratio:.2f}")
        print(f"Max Drawdown: {metrics.max_drawdown:.2%}")
        print(f"Win Rate: {metrics.win_rate:.2%}")
        print(f"Profit Factor: {metrics.profit_factor:.2f}")
        print(f"Total Trades: {metrics.total_trades}")
        print("\nREMEMBER: A 90% win rate is unrealistic. Focus on positive expectancy!")
        
    else:
        # Run live trading
        bot = TradingBot(args.config)
        await bot.run()

if __name__ == "__main__":
    asyncio.run(main())