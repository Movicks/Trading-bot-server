#!/usr/bin/env python3
"""
Trading Bot Runner Script

Convenience script for running the trading bot in different modes
with proper configuration and environment setup.
"""

import os
import sys
import argparse
import subprocess
import logging
from pathlib import Path
from typing import List, Optional
from dotenv import load_dotenv

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class TradingBotRunner:
    """Trading bot runner with multiple execution modes."""
    
    def __init__(self, project_root: str = None):
        self.project_root = Path(project_root or os.getcwd())
        self.src_dir = self.project_root / 'src'
        
        # Load environment variables
        env_file = self.project_root / '.env'
        if env_file.exists():
            load_dotenv(env_file)
        
        # Add src directory to Python path
        sys.path.insert(0, str(self.src_dir))
    
    def run_setup(self) -> None:
        """Run initial setup."""
        logger.info("Running trading bot setup...")
        
        setup_script = self.project_root / 'setup.py'
        if not setup_script.exists():
            logger.error("Setup script not found!")
            return
        
        try:
            subprocess.run([sys.executable, str(setup_script)], check=True)
            logger.info("Setup completed successfully")
        except subprocess.CalledProcessError as e:
            logger.error(f"Setup failed: {e}")
            sys.exit(1)
    
    def run_backtest(self, 
                    start_date: str = None,
                    end_date: str = None,
                    symbols: List[str] = None,
                    strategy: str = 'momentum',
                    initial_capital: float = 100000,
                    walk_forward: bool = False,
                    stress_test: bool = False) -> None:
        """Run backtesting mode."""
        logger.info("Starting backtest mode...")
        
        cmd = [
            sys.executable,
            str(self.src_dir / 'trading_bot.py'),
            '--mode', 'backtest',
            '--strategy', strategy,
            '--initial-capital', str(initial_capital)
        ]
        
        if start_date:
            cmd.extend(['--start-date', start_date])
        
        if end_date:
            cmd.extend(['--end-date', end_date])
        
        if symbols:
            cmd.extend(['--symbols'] + symbols)
        
        if walk_forward:
            cmd.append('--walk-forward')
        
        if stress_test:
            cmd.append('--stress-test')
        
        try:
            subprocess.run(cmd, check=True)
            logger.info("Backtest completed successfully")
        except subprocess.CalledProcessError as e:
            logger.error(f"Backtest failed: {e}")
            sys.exit(1)
    
    def run_paper_trading(self, 
                         strategy: str = 'momentum',
                         dry_run: bool = False) -> None:
        """Run paper trading mode."""
        logger.info("Starting paper trading mode...")
        
        cmd = [
            sys.executable,
            str(self.src_dir / 'trading_bot.py'),
            '--mode', 'live',
            '--paper-trading',
            '--strategy', strategy
        ]
        
        if dry_run:
            cmd.append('--dry-run')
        
        try:
            subprocess.run(cmd, check=True)
        except KeyboardInterrupt:
            logger.info("Paper trading stopped by user")
        except subprocess.CalledProcessError as e:
            logger.error(f"Paper trading failed: {e}")
            sys.exit(1)
    
    def run_live_trading(self, 
                        strategy: str = 'momentum',
                        confirm: bool = False) -> None:
        """Run live trading mode."""
        if not confirm:
            response = input(
                "\n⚠️  WARNING: This will start LIVE TRADING with real money!\n"
                "Are you sure you want to continue? (type 'YES' to confirm): "
            )
            if response != 'YES':
                logger.info("Live trading cancelled by user")
                return
        
        logger.info("Starting live trading mode...")
        
        cmd = [
            sys.executable,
            str(self.src_dir / 'trading_bot.py'),
            '--mode', 'live',
            '--strategy', strategy
        ]
        
        try:
            subprocess.run(cmd, check=True)
        except KeyboardInterrupt:
            logger.info("Live trading stopped by user")
        except subprocess.CalledProcessError as e:
            logger.error(f"Live trading failed: {e}")
            sys.exit(1)
    
    def run_api_server(self, 
                      host: str = '0.0.0.0',
                      port: int = 8000,
                      debug: bool = False) -> None:
        """Run API server."""
        logger.info(f"Starting API server on {host}:{port}...")
        
        cmd = [
            sys.executable,
            str(self.src_dir / 'api' / 'api_server.py'),
            '--host', host,
            '--port', str(port)
        ]
        
        if debug:
            cmd.append('--debug')
        
        try:
            subprocess.run(cmd, check=True)
        except KeyboardInterrupt:
            logger.info("API server stopped by user")
        except subprocess.CalledProcessError as e:
            logger.error(f"API server failed: {e}")
            sys.exit(1)
    
    def run_data_pipeline(self, 
                         symbols: List[str] = None,
                         start_date: str = None,
                         end_date: str = None) -> None:
        """Run data pipeline to fetch and process market data."""
        logger.info("Running data pipeline...")
        
        try:
            from data.data_pipeline import DataPipeline
            
            pipeline = DataPipeline()
            
            if symbols:
                for symbol in symbols:
                    logger.info(f"Processing data for {symbol}")
                    data = pipeline.fetch_market_data(
                        symbol=symbol,
                        start_date=start_date,
                        end_date=end_date
                    )
                    if data is not None:
                        pipeline.store_market_data(data, symbol)
                        logger.info(f"Data stored for {symbol}")
            else:
                logger.info("Running full data pipeline")
                pipeline.run_pipeline()
            
            logger.info("Data pipeline completed successfully")
            
        except Exception as e:
            logger.error(f"Data pipeline failed: {e}")
            sys.exit(1)
    
    def run_monitoring(self) -> None:
        """Run monitoring service."""
        logger.info("Starting monitoring service...")
        
        try:
            from monitoring.monitor import Monitor
            
            monitor = Monitor()
            monitor.start()
            
            logger.info("Monitoring service started")
            
            # Keep running
            try:
                while True:
                    import time
                    time.sleep(1)
            except KeyboardInterrupt:
                logger.info("Stopping monitoring service...")
                monitor.stop()
                
        except Exception as e:
            logger.error(f"Monitoring service failed: {e}")
            sys.exit(1)
    
    def run_docker_services(self, 
                           service: str = None,
                           detached: bool = True) -> None:
        """Run Docker services."""
        logger.info("Starting Docker services...")
        
        compose_file = self.project_root / 'docker-compose.yml'
        if not compose_file.exists():
            logger.error("docker-compose.yml not found!")
            return
        
        cmd = ['docker-compose', 'up']
        
        if detached:
            cmd.append('-d')
        
        if service:
            cmd.append(service)
        
        try:
            subprocess.run(cmd, cwd=self.project_root, check=True)
            logger.info("Docker services started successfully")
        except subprocess.CalledProcessError as e:
            logger.error(f"Docker services failed: {e}")
            sys.exit(1)
    
    def stop_docker_services(self) -> None:
        """Stop Docker services."""
        logger.info("Stopping Docker services...")
        
        try:
            subprocess.run(
                ['docker-compose', 'down'],
                cwd=self.project_root,
                check=True
            )
            logger.info("Docker services stopped successfully")
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to stop Docker services: {e}")
    
    def show_status(self) -> None:
        """Show system status."""
        logger.info("Trading Bot System Status")
        logger.info("=" * 40)
        
        # Check Docker services
        try:
            result = subprocess.run(
                ['docker-compose', 'ps'],
                cwd=self.project_root,
                capture_output=True,
                text=True
            )
            if result.returncode == 0:
                logger.info("Docker Services:")
                logger.info(result.stdout)
            else:
                logger.warning("Docker services not running")
        except FileNotFoundError:
            logger.warning("Docker not available")
        
        # Check API server
        try:
            import requests
            response = requests.get('http://localhost:8000/health', timeout=5)
            if response.status_code == 200:
                logger.info("✓ API Server: Running")
            else:
                logger.warning("✗ API Server: Not responding")
        except Exception:
            logger.warning("✗ API Server: Not available")
        
        # Check database
        try:
            import psycopg2
            conn = psycopg2.connect(
                host=os.getenv('POSTGRES_HOST', 'localhost'),
                port=os.getenv('POSTGRES_PORT', '5432'),
                database=os.getenv('POSTGRES_DB', 'trading_bot'),
                user=os.getenv('POSTGRES_USER', 'trading_user'),
                password=os.getenv('POSTGRES_PASSWORD', '')
            )
            conn.close()
            logger.info("✓ Database: Connected")
        except Exception:
            logger.warning("✗ Database: Not available")
        
        # Check Redis
        try:
            import redis
            r = redis.Redis(
                host=os.getenv('REDIS_HOST', 'localhost'),
                port=int(os.getenv('REDIS_PORT', '6379')),
                password=os.getenv('REDIS_PASSWORD', None)
            )
            r.ping()
            logger.info("✓ Redis: Connected")
        except Exception:
            logger.warning("✗ Redis: Not available")

def main():
    """Main function with command line interface."""
    parser = argparse.ArgumentParser(
        description='Trading Bot Runner',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run.py setup                          # Run initial setup
  python run.py backtest --start-date 2023-01-01 --end-date 2023-12-31
  python run.py paper                          # Start paper trading
  python run.py live                           # Start live trading (with confirmation)
  python run.py api                            # Start API server
  python run.py docker                         # Start all Docker services
  python run.py status                         # Show system status
        """
    )
    
    subparsers = parser.add_subparsers(dest='command', help='Available commands')
    
    # Setup command
    subparsers.add_parser('setup', help='Run initial setup')
    
    # Backtest command
    backtest_parser = subparsers.add_parser('backtest', help='Run backtesting')
    backtest_parser.add_argument('--start-date', help='Start date (YYYY-MM-DD)')
    backtest_parser.add_argument('--end-date', help='End date (YYYY-MM-DD)')
    backtest_parser.add_argument('--symbols', nargs='+', help='Symbols to test')
    backtest_parser.add_argument('--strategy', default='momentum', help='Strategy to use')
    backtest_parser.add_argument('--initial-capital', type=float, default=100000, help='Initial capital')
    backtest_parser.add_argument('--walk-forward', action='store_true', help='Use walk-forward analysis')
    backtest_parser.add_argument('--stress-test', action='store_true', help='Run stress tests')
    
    # Paper trading command
    paper_parser = subparsers.add_parser('paper', help='Run paper trading')
    paper_parser.add_argument('--strategy', default='momentum', help='Strategy to use')
    paper_parser.add_argument('--dry-run', action='store_true', help='Dry run mode')
    
    # Live trading command
    live_parser = subparsers.add_parser('live', help='Run live trading')
    live_parser.add_argument('--strategy', default='momentum', help='Strategy to use')
    live_parser.add_argument('--confirm', action='store_true', help='Skip confirmation prompt')
    
    # API server command
    api_parser = subparsers.add_parser('api', help='Run API server')
    api_parser.add_argument('--host', default='0.0.0.0', help='Host to bind to')
    api_parser.add_argument('--port', type=int, default=8000, help='Port to bind to')
    api_parser.add_argument('--debug', action='store_true', help='Enable debug mode')
    
    # Data pipeline command
    data_parser = subparsers.add_parser('data', help='Run data pipeline')
    data_parser.add_argument('--symbols', nargs='+', help='Symbols to process')
    data_parser.add_argument('--start-date', help='Start date (YYYY-MM-DD)')
    data_parser.add_argument('--end-date', help='End date (YYYY-MM-DD)')
    
    # Monitoring command
    subparsers.add_parser('monitor', help='Run monitoring service')
    
    # Docker commands
    docker_parser = subparsers.add_parser('docker', help='Manage Docker services')
    docker_parser.add_argument('--service', help='Specific service to start')
    docker_parser.add_argument('--foreground', action='store_true', help='Run in foreground')
    
    subparsers.add_parser('stop', help='Stop Docker services')
    subparsers.add_parser('status', help='Show system status')
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        return
    
    runner = TradingBotRunner()
    
    try:
        if args.command == 'setup':
            runner.run_setup()
        
        elif args.command == 'backtest':
            runner.run_backtest(
                start_date=args.start_date,
                end_date=args.end_date,
                symbols=args.symbols,
                strategy=args.strategy,
                initial_capital=args.initial_capital,
                walk_forward=args.walk_forward,
                stress_test=args.stress_test
            )
        
        elif args.command == 'paper':
            runner.run_paper_trading(
                strategy=args.strategy,
                dry_run=args.dry_run
            )
        
        elif args.command == 'live':
            runner.run_live_trading(
                strategy=args.strategy,
                confirm=args.confirm
            )
        
        elif args.command == 'api':
            runner.run_api_server(
                host=args.host,
                port=args.port,
                debug=args.debug
            )
        
        elif args.command == 'data':
            runner.run_data_pipeline(
                symbols=args.symbols,
                start_date=args.start_date,
                end_date=args.end_date
            )
        
        elif args.command == 'monitor':
            runner.run_monitoring()
        
        elif args.command == 'docker':
            runner.run_docker_services(
                service=args.service,
                detached=not args.foreground
            )
        
        elif args.command == 'stop':
            runner.stop_docker_services()
        
        elif args.command == 'status':
            runner.show_status()
        
    except KeyboardInterrupt:
        logger.info("Operation cancelled by user")
    except Exception as e:
        logger.error(f"Command failed: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()