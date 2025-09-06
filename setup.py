#!/usr/bin/env python3
"""
Trading Bot Setup Script

This script handles the initial setup and configuration of the trading bot system.
It creates necessary directories, initializes databases, and validates the environment.
"""

import os
import sys
import subprocess
import shutil
import logging
from pathlib import Path
from typing import Dict, List, Optional
import yaml
import psycopg2
import redis
from dotenv import load_dotenv

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class TradingBotSetup:
    """Trading bot setup and configuration manager."""
    
    def __init__(self, project_root: str = None):
        self.project_root = Path(project_root or os.getcwd())
        self.config_dir = self.project_root / 'config'
        self.data_dir = self.project_root / 'data'
        self.logs_dir = self.project_root / 'logs'
        self.backups_dir = self.project_root / 'backups'
        
        # Load environment variables
        env_file = self.project_root / '.env'
        if env_file.exists():
            load_dotenv(env_file)
        
    def create_directories(self) -> None:
        """Create necessary project directories."""
        logger.info("Creating project directories...")
        
        directories = [
            self.data_dir / 'market_data',
            self.data_dir / 'performance',
            self.data_dir / 'backtests',
            self.data_dir / 'models',
            self.logs_dir,
            self.backups_dir,
            self.project_root / 'monitoring' / 'grafana' / 'dashboards',
            self.project_root / 'monitoring' / 'grafana' / 'provisioning' / 'datasources',
            self.project_root / 'monitoring' / 'grafana' / 'provisioning' / 'dashboards',
            self.project_root / 'monitoring' / 'logstash' / 'pipeline',
            self.project_root / 'nginx',
            self.project_root / 'scripts',
        ]
        
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
            logger.info(f"Created directory: {directory}")
    
    def copy_env_file(self) -> None:
        """Copy .env.example to .env if it doesn't exist."""
        env_example = self.project_root / '.env.example'
        env_file = self.project_root / '.env'
        
        if not env_file.exists() and env_example.exists():
            shutil.copy2(env_example, env_file)
            logger.info("Copied .env.example to .env")
            logger.warning("Please update .env file with your actual configuration values!")
        elif env_file.exists():
            logger.info(".env file already exists")
        else:
            logger.error(".env.example file not found!")
    
    def install_dependencies(self) -> None:
        """Install Python dependencies."""
        logger.info("Installing Python dependencies...")
        
        requirements_file = self.project_root / 'requirements.txt'
        if not requirements_file.exists():
            logger.error("requirements.txt not found!")
            return
        
        try:
            subprocess.run([
                sys.executable, '-m', 'pip', 'install', '-r', str(requirements_file)
            ], check=True)
            logger.info("Dependencies installed successfully")
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to install dependencies: {e}")
            raise
    
    def validate_environment(self) -> Dict[str, bool]:
        """Validate environment configuration."""
        logger.info("Validating environment configuration...")
        
        validation_results = {
            'env_file': False,
            'config_file': False,
            'postgres': False,
            'redis': False,
            'alpaca_keys': False,
        }
        
        # Check .env file
        env_file = self.project_root / '.env'
        validation_results['env_file'] = env_file.exists()
        
        # Check config file
        config_file = self.config_dir / 'config.yaml'
        validation_results['config_file'] = config_file.exists()
        
        # Check database connections
        validation_results['postgres'] = self._test_postgres_connection()
        validation_results['redis'] = self._test_redis_connection()
        
        # Check API keys
        validation_results['alpaca_keys'] = self._validate_alpaca_keys()
        
        return validation_results
    
    def _test_postgres_connection(self) -> bool:
        """Test PostgreSQL connection."""
        try:
            conn = psycopg2.connect(
                host=os.getenv('POSTGRES_HOST', 'localhost'),
                port=os.getenv('POSTGRES_PORT', '5432'),
                database=os.getenv('POSTGRES_DB', 'trading_bot'),
                user=os.getenv('POSTGRES_USER', 'trading_user'),
                password=os.getenv('POSTGRES_PASSWORD', '')
            )
            conn.close()
            logger.info("PostgreSQL connection successful")
            return True
        except Exception as e:
            logger.warning(f"PostgreSQL connection failed: {e}")
            return False
    
    def _test_redis_connection(self) -> bool:
        """Test Redis connection."""
        try:
            r = redis.Redis(
                host=os.getenv('REDIS_HOST', 'localhost'),
                port=int(os.getenv('REDIS_PORT', '6379')),
                password=os.getenv('REDIS_PASSWORD', None),
                db=int(os.getenv('REDIS_DB', '0'))
            )
            r.ping()
            logger.info("Redis connection successful")
            return True
        except Exception as e:
            logger.warning(f"Redis connection failed: {e}")
            return False
    
    def _validate_alpaca_keys(self) -> bool:
        """Validate Alpaca API keys."""
        api_key = os.getenv('ALPACA_API_KEY')
        secret_key = os.getenv('ALPACA_SECRET_KEY')
        
        if not api_key or not secret_key:
            logger.warning("Alpaca API keys not configured")
            return False
        
        if api_key.startswith('your_') or secret_key.startswith('your_'):
            logger.warning("Alpaca API keys appear to be placeholder values")
            return False
        
        logger.info("Alpaca API keys configured")
        return True
    
    def create_database_schema(self) -> None:
        """Create database schema and tables."""
        logger.info("Creating database schema...")
        
        try:
            conn = psycopg2.connect(
                host=os.getenv('POSTGRES_HOST', 'localhost'),
                port=os.getenv('POSTGRES_PORT', '5432'),
                database=os.getenv('POSTGRES_DB', 'trading_bot'),
                user=os.getenv('POSTGRES_USER', 'trading_user'),
                password=os.getenv('POSTGRES_PASSWORD', '')
            )
            
            with conn.cursor() as cursor:
                # Create tables
                schema_sql = """
                -- Market data table
                CREATE TABLE IF NOT EXISTS market_data (
                    id SERIAL PRIMARY KEY,
                    symbol VARCHAR(10) NOT NULL,
                    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
                    open DECIMAL(10,4),
                    high DECIMAL(10,4),
                    low DECIMAL(10,4),
                    close DECIMAL(10,4),
                    volume BIGINT,
                    adjusted_close DECIMAL(10,4),
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    UNIQUE(symbol, timestamp)
                );
                
                -- Performance metrics table
                CREATE TABLE IF NOT EXISTS performance_metrics (
                    id SERIAL PRIMARY KEY,
                    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
                    total_return DECIMAL(10,6),
                    sharpe_ratio DECIMAL(10,6),
                    max_drawdown DECIMAL(10,6),
                    win_rate DECIMAL(5,4),
                    profit_factor DECIMAL(10,6),
                    total_trades INTEGER,
                    portfolio_value DECIMAL(15,2),
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );
                
                -- Trades table
                CREATE TABLE IF NOT EXISTS trades (
                    id SERIAL PRIMARY KEY,
                    symbol VARCHAR(10) NOT NULL,
                    side VARCHAR(4) NOT NULL,
                    quantity DECIMAL(15,6) NOT NULL,
                    price DECIMAL(10,4) NOT NULL,
                    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
                    order_id VARCHAR(50),
                    commission DECIMAL(10,4),
                    pnl DECIMAL(15,2),
                    strategy VARCHAR(50),
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );
                
                -- Alerts table
                CREATE TABLE IF NOT EXISTS alerts (
                    id SERIAL PRIMARY KEY,
                    severity VARCHAR(20) NOT NULL,
                    message TEXT NOT NULL,
                    alert_type VARCHAR(50) NOT NULL,
                    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
                    acknowledged BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );
                
                -- Create indexes
                CREATE INDEX IF NOT EXISTS idx_market_data_symbol_timestamp ON market_data(symbol, timestamp);
                CREATE INDEX IF NOT EXISTS idx_performance_metrics_timestamp ON performance_metrics(timestamp);
                CREATE INDEX IF NOT EXISTS idx_trades_symbol_timestamp ON trades(symbol, timestamp);
                CREATE INDEX IF NOT EXISTS idx_alerts_timestamp ON alerts(timestamp);
                """
                
                cursor.execute(schema_sql)
                conn.commit()
                
            conn.close()
            logger.info("Database schema created successfully")
            
        except Exception as e:
            logger.error(f"Failed to create database schema: {e}")
            raise
    
    def run_initial_backtest(self) -> None:
        """Run an initial backtest to validate the system."""
        logger.info("Running initial validation backtest...")
        
        try:
            # Import here to avoid circular imports
            sys.path.append(str(self.project_root / 'src'))
            from backtesting.backtest_engine import BacktestEngine
            from strategies.momentum_strategy import MomentumStrategy
            
            # Create a simple validation backtest
            strategy = MomentumStrategy()
            engine = BacktestEngine(
                initial_capital=100000,
                start_date='2023-01-01',
                end_date='2023-12-31'
            )
            
            # Run backtest with a small universe
            symbols = ['AAPL', 'MSFT', 'GOOGL']
            results = engine.run_backtest(strategy, symbols)
            
            logger.info(f"Validation backtest completed:")
            logger.info(f"Total Return: {results.total_return:.2%}")
            logger.info(f"Sharpe Ratio: {results.sharpe_ratio:.2f}")
            logger.info(f"Max Drawdown: {results.max_drawdown:.2%}")
            
        except Exception as e:
            logger.warning(f"Initial backtest failed: {e}")
            logger.warning("This is normal if market data is not yet available")
    
    def print_setup_summary(self, validation_results: Dict[str, bool]) -> None:
        """Print setup summary and next steps."""
        logger.info("\n" + "="*60)
        logger.info("TRADING BOT SETUP SUMMARY")
        logger.info("="*60)
        
        for check, passed in validation_results.items():
            status = "✓ PASS" if passed else "✗ FAIL"
            logger.info(f"{check.replace('_', ' ').title()}: {status}")
        
        logger.info("\n" + "="*60)
        logger.info("NEXT STEPS")
        logger.info("="*60)
        
        if not validation_results['env_file']:
            logger.info("1. Update .env file with your configuration")
        
        if not validation_results['postgres']:
            logger.info("2. Start PostgreSQL database (docker-compose up postgres)")
        
        if not validation_results['redis']:
            logger.info("3. Start Redis cache (docker-compose up redis)")
        
        if not validation_results['alpaca_keys']:
            logger.info("4. Configure Alpaca API keys in .env file")
        
        logger.info("5. Run 'python src/trading_bot.py --mode backtest' to test")
        logger.info("6. Run 'docker-compose up' to start all services")
        logger.info("7. Access dashboard at http://localhost:8000")
        
        logger.info("\n" + "="*60)
        logger.info("IMPORTANT SAFETY NOTES")
        logger.info("="*60)
        logger.info("• Start with paper trading (PAPER_TRADING=true)")
        logger.info("• Test thoroughly before using real money")
        logger.info("• Monitor risk limits and stop-loss settings")
        logger.info("• A 90% win rate is unrealistic - focus on expectancy")
        logger.info("• Always have a rollback plan for live trading")

def main():
    """Main setup function."""
    print("Trading Bot Setup Script")
    print("========================\n")
    
    setup = TradingBotSetup()
    
    try:
        # Run setup steps
        setup.create_directories()
        setup.copy_env_file()
        setup.install_dependencies()
        
        # Validate environment
        validation_results = setup.validate_environment()
        
        # Create database schema if PostgreSQL is available
        if validation_results['postgres']:
            setup.create_database_schema()
        
        # Run initial backtest if possible
        if validation_results['config_file']:
            setup.run_initial_backtest()
        
        # Print summary
        setup.print_setup_summary(validation_results)
        
    except Exception as e:
        logger.error(f"Setup failed: {e}")
        sys.exit(1)
    
    logger.info("\nSetup completed successfully!")

if __name__ == '__main__':
    main()