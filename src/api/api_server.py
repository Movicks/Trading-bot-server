"""API Server

Provides REST API endpoints for monitoring, controlling, and interacting
with the trading bot system.
"""

from fastapi import FastAPI, HTTPException, Depends, BackgroundTasks, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import asyncio
import pandas as pd
import numpy as np
import yaml
import logging
import json
import sys
from pathlib import Path
import uvicorn
from contextlib import asynccontextmanager
import jwt
from passlib.context import CryptContext
from enum import Enum
import sqlite3
import re
import os


# Import our modules
sys.path.append(str(Path(__file__).parent.parent))
from trading_bot import TradingBot
from monitoring.monitor import Monitor
from backtesting.backtest_engine import BacktestEngine
from data.data_pipeline import DataPipeline
from strategies.momentum_strategy import MomentumStrategy

logger = logging.getLogger(__name__)

# Pydantic models for API
class BotStatus(BaseModel):
    is_running: bool
    is_trading_hours: bool
    portfolio_value: float
    daily_pnl: float
    active_positions: int
    active_orders: int
    error_count: int
    last_error: Optional[str]
    kill_switch_active: bool

class OrderRequest(BaseModel):
    symbol: str
    side: str  # 'buy' or 'sell'
    quantity: float
    order_type: str = 'market'  # 'market' or 'limit'
    price: Optional[float] = None
    force: bool = False  # Override risk checks

class BacktestRequest(BaseModel):
    start_date: str
    end_date: str
    initial_capital: float = 100000
    symbols: Optional[List[str]] = None
    strategy_params: Optional[Dict[str, Any]] = None

class ConfigUpdate(BaseModel):
    section: str
    key: str
    value: Any

class AlertResponse(BaseModel):
    id: str
    timestamp: datetime
    severity: str
    title: str
    message: str
    acknowledged: bool
    resolved: bool

class MetricResponse(BaseModel):
    name: str
    value: float
    timestamp: datetime
    metric_type: str

class PerformanceMetrics(BaseModel):
    total_return: float
    annual_return: float
    sharpe_ratio: float
    sortino_ratio: float
    max_drawdown: float
    win_rate: float
    profit_factor: float
    total_trades: int

class UserCredentials(BaseModel):
    username: str
    password: str

class UserSignup(BaseModel):
    username: str
    email: str
    password: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None

class Token(BaseModel):
    access_token: str
    token_type: str

# Security
security = HTTPBearer()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Global variables
trading_bot: Optional[TradingBot] = None
monitor: Optional[Monitor] = None
config: Dict = {}
bot_task: Optional[asyncio.Task] = None
monitor_task: Optional[asyncio.Task] = None

# Authentication
def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, config.get('api', {}).get('secret_key', 'secret'), algorithm="HS256")

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            credentials.credentials, 
            config.get('api', {}).get('secret_key', 'secret'), 
            algorithms=["HS256"]
        )
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except jwt.PyJWTError:
        raise credentials_exception
    
    # In production, validate user against database
    return {"username": username}

# Database connection
def get_db_connection():
    """Get SQLite database connection"""
    db_path = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'users.db')
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def init_users_db():
    """Initialize users database table"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                first_name TEXT,
                last_name TEXT,
                is_active BOOLEAN DEFAULT 1,
                is_admin BOOLEAN DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_login TIMESTAMP
            )
        ''')
        
        # Create indexes
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_username ON users(username)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_email ON users(email)')
        
        conn.commit()
    finally:
        conn.close()

def validate_email(email: str) -> bool:
    """Validate email format"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def validate_password(password: str) -> bool:
    """Validate password strength"""
    # At least 8 characters, one uppercase, one lowercase, one digit
    if len(password) < 8:
        return False
    if not re.search(r'[A-Z]', password):
        return False
    if not re.search(r'[a-z]', password):
        return False
    if not re.search(r'\d', password):
        return False
    return True

# Lifespan management
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    global trading_bot, monitor, config
    
    # Load configuration
    config_path = "config/config.yaml"
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)
    
    # Initialize components
    trading_bot = TradingBot(config_path)
    monitor = Monitor(config_path)
    
    # Initialize users database
    init_users_db()
    
    logger.info("API server started")
    
    yield
    
    # Shutdown
    if bot_task and not bot_task.done():
        bot_task.cancel()
    
    if monitor_task and not monitor_task.done():
        monitor_task.cancel()
    
    if trading_bot:
        await trading_bot.shutdown()
    
    if monitor:
        await monitor.stop_monitoring()
    
    logger.info("API server stopped")

# Create FastAPI app
app = FastAPI(
    title="Trading Bot API",
    description="REST API for trading bot monitoring and control",
    version="1.0.0",
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Authentication endpoints
@app.post("/auth/login", response_model=Token)
async def login(credentials: UserCredentials):
    """Authenticate user and return access token"""
    # In production, validate against user database
    api_config = config.get('api', {})
    valid_users = api_config.get('users', {'admin': 'admin'})
    
    if credentials.username not in valid_users:
        raise HTTPException(status_code=401, detail="Invalid username")
    
    # For demo purposes, using simple password check
    # In production, use hashed passwords
    if valid_users[credentials.username] != credentials.password:
        raise HTTPException(status_code=401, detail="Invalid password")
    
    access_token_expires = timedelta(minutes=api_config.get('token_expire_minutes', 60))
    access_token = create_access_token(
        data={"sub": credentials.username}, expires_delta=access_token_expires
    )
    
    return {"access_token": access_token, "token_type": "bearer"}

@app.post("/auth/signup", response_model=Token)
async def signup(user_data: UserSignup):
    """Register a new user"""
    # Validate input
    if not validate_email(user_data.email):
        raise HTTPException(status_code=400, detail="Invalid email format")
    
    if not validate_password(user_data.password):
        raise HTTPException(
            status_code=400, 
            detail="Password must be at least 8 characters with uppercase, lowercase, and digit"
        )
    
    # Check if username or email already exists
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute(
            "SELECT id FROM users WHERE username = ? OR email = ?",
            (user_data.username, user_data.email)
        )
        
        if cursor.fetchone():
            raise HTTPException(status_code=400, detail="Username or email already exists")
        
        # Hash password and create user
        password_hash = get_password_hash(user_data.password)
        
        cursor.execute(
            """
            INSERT INTO users (username, email, password_hash, first_name, last_name)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_data.username, user_data.email, password_hash, 
             user_data.first_name, user_data.last_name)
        )
        
        user_id = cursor.lastrowid
        conn.commit()
        
        # Generate access token
        api_config = config.get('api', {})
        access_token_expires = timedelta(minutes=api_config.get('token_expire_minutes', 60))
        access_token = create_access_token(
            data={"sub": user_data.username}, expires_delta=access_token_expires
        )
        
        return {"access_token": access_token, "token_type": "bearer"}
        
    except sqlite3.IntegrityError as e:
        logger.error(f"Database integrity error during signup: {e}")
        raise HTTPException(status_code=400, detail="Username or email already exists")
    
    except Exception as e:
        logger.error(f"Error during signup: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")
    
    finally:
        if conn:
            conn.close()

# Bot control endpoints
@app.get("/bot/status", response_model=BotStatus)
async def get_bot_status(current_user: dict = Depends(get_current_user)):
    """Get current bot status"""
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    status = trading_bot.get_status()
    return BotStatus(**status)

@app.post("/bot/start")
async def start_bot(background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    """Start the trading bot"""
    global bot_task, monitor_task
    
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    if bot_task and not bot_task.done():
        raise HTTPException(status_code=400, detail="Bot is already running")
    
    # Start bot
    bot_task = asyncio.create_task(trading_bot.run())
    
    # Start monitoring
    if monitor:
        monitor_task = asyncio.create_task(monitor.start_monitoring())
    
    logger.info("Trading bot started via API")
    return {"message": "Trading bot started successfully"}

@app.post("/bot/stop")
async def stop_bot(current_user: dict = Depends(get_current_user)):
    """Stop the trading bot"""
    global bot_task, monitor_task
    
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    # Stop bot
    trading_bot.shutdown_requested = True
    
    if bot_task and not bot_task.done():
        bot_task.cancel()
    
    # Stop monitoring
    if monitor and monitor_task and not monitor_task.done():
        monitor_task.cancel()
    
    await trading_bot.shutdown()
    
    logger.info("Trading bot stopped via API")
    return {"message": "Trading bot stopped successfully"}

@app.post("/bot/emergency_stop")
async def emergency_stop(current_user: dict = Depends(get_current_user)):
    """Emergency stop - cancel all orders and stop bot"""
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    # Cancel all orders
    await trading_bot.execution_engine.emergency_cancel_all()
    
    # Activate kill switch
    trading_bot.risk_manager.kill_switch_active = True
    
    # Stop bot
    await stop_bot(current_user)
    
    logger.critical("Emergency stop activated via API")
    return {"message": "Emergency stop executed - all orders cancelled"}

# Portfolio endpoints
@app.get("/portfolio/summary")
async def get_portfolio_summary(current_user: dict = Depends(get_current_user)):
    """Get portfolio summary"""
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    portfolio = trading_bot.portfolio
    
    return {
        "total_value": portfolio.get_total_value(),
        "cash": portfolio.cash,
        "positions_value": sum(pos.market_value for pos in portfolio.positions.values()),
        "unrealized_pnl": sum(pos.unrealized_pnl for pos in portfolio.positions.values()),
        "realized_pnl": portfolio.realized_pnl,
        "position_count": len(portfolio.positions)
    }

@app.get("/portfolio/positions")
async def get_positions(current_user: dict = Depends(get_current_user)):
    """Get current positions"""
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    positions = []
    for symbol, position in trading_bot.portfolio.positions.items():
        positions.append({
            "symbol": symbol,
            "quantity": position.quantity,
            "avg_price": position.avg_price,
            "market_value": position.market_value,
            "unrealized_pnl": position.unrealized_pnl,
            "weight": position.market_value / trading_bot.portfolio.get_total_value() if trading_bot.portfolio.get_total_value() > 0 else 0
        })
    
    return {"positions": positions}

@app.get("/portfolio/orders")
async def get_orders(current_user: dict = Depends(get_current_user)):
    """Get active orders"""
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    orders = []
    for order in trading_bot.execution_engine.active_orders.values():
        orders.append({
            "id": order.id,
            "symbol": order.symbol,
            "side": order.side.value,
            "quantity": order.quantity,
            "order_type": order.order_type.value,
            "price": order.price,
            "status": order.status.value,
            "timestamp": order.timestamp
        })
    
    return {"orders": orders}

# Trading endpoints
@app.post("/trading/order")
async def submit_order(order_request: OrderRequest, current_user: dict = Depends(get_current_user)):
    """Submit a manual trading order"""
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    try:
        from execution.execution_engine import Order, OrderType, OrderSide
        
        # Create order
        order = Order(
            symbol=order_request.symbol,
            side=OrderSide(order_request.side.lower()),
            quantity=order_request.quantity,
            order_type=OrderType(order_request.order_type.lower()),
            price=order_request.price
        )
        
        # Risk check (unless forced)
        if not order_request.force:
            signal = {
                'symbol': order_request.symbol,
                'side': order_request.side,
                'quantity': order_request.quantity
            }
            
            can_trade, risk_alerts = trading_bot.risk_manager.check_pre_trade_risk(
                signal, trading_bot.portfolio
            )
            
            if not can_trade:
                alert_messages = [alert.message for alert in risk_alerts if alert.action_required]
                raise HTTPException(
                    status_code=400, 
                    detail=f"Order blocked by risk management: {'; '.join(alert_messages)}"
                )
        
        # Submit order
        success = await trading_bot.execution_engine.submit_order(order)
        
        if success:
            logger.info(f"Manual order submitted via API: {order.symbol} {order.side.value} {order.quantity}")
            return {"message": "Order submitted successfully", "order_id": order.id}
        else:
            raise HTTPException(status_code=500, detail="Failed to submit order")
            
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid order parameters: {e}")
    except Exception as e:
        logger.error(f"Error submitting manual order: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/trading/order/{order_id}")
async def cancel_order(order_id: str, current_user: dict = Depends(get_current_user)):
    """Cancel an active order"""
    if not trading_bot:
        raise HTTPException(status_code=503, detail="Trading bot not initialized")
    
    success = await trading_bot.execution_engine.cancel_order(order_id)
    
    if success:
        return {"message": f"Order {order_id} cancelled successfully"}
    else:
        raise HTTPException(status_code=404, detail="Order not found or cannot be cancelled")

# Backtesting endpoints
@app.post("/backtest/run", response_model=PerformanceMetrics)
async def run_backtest(request: BacktestRequest, current_user: dict = Depends(get_current_user)):
    """Run a backtest"""
    try:
        # Initialize components for backtest
        data_pipeline = DataPipeline()
        strategy = MomentumStrategy()
        backtest_engine = BacktestEngine()
        
        # Override config if provided
        if request.strategy_params:
            strategy.config.update(request.strategy_params)
        
        # Load data
        symbols = request.symbols or config['market']['universe']
        data = data_pipeline.fetch_market_data(
            symbols, request.start_date, request.end_date
        )
        
        if not data:
            raise HTTPException(status_code=400, detail="No data available for backtest")
        
        # Train strategy
        strategy.fit(data)
        
        # Run backtest
        portfolio, metrics = backtest_engine.run_backtest(strategy, data)
        
        logger.info(f"Backtest completed via API: {request.start_date} to {request.end_date}")
        
        return PerformanceMetrics(
            total_return=metrics.total_return,
            annual_return=metrics.annual_return,
            sharpe_ratio=metrics.sharpe_ratio,
            sortino_ratio=metrics.sortino_ratio,
            max_drawdown=metrics.max_drawdown,
            win_rate=metrics.win_rate,
            profit_factor=metrics.profit_factor,
            total_trades=metrics.total_trades
        )
        
    except Exception as e:
        logger.error(f"Backtest error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Monitoring endpoints
@app.get("/monitoring/dashboard")
async def get_dashboard(current_user: dict = Depends(get_current_user)):
    """Get monitoring dashboard data"""
    if not monitor:
        raise HTTPException(status_code=503, detail="Monitor not initialized")
    
    # Update monitor with current bot status
    if trading_bot:
        bot_status = trading_bot.get_status()
        monitor.update_from_trading_bot(bot_status)
    
    return monitor.get_dashboard_data()

@app.get("/monitoring/alerts", response_model=List[AlertResponse])
async def get_alerts(current_user: dict = Depends(get_current_user)):
    """Get active alerts"""
    if not monitor:
        raise HTTPException(status_code=503, detail="Monitor not initialized")
    
    alerts = monitor.alert_manager.get_active_alerts()
    
    return [
        AlertResponse(
            id=alert.id,
            timestamp=alert.timestamp,
            severity=alert.severity.value,
            title=alert.title,
            message=alert.message,
            acknowledged=alert.acknowledged,
            resolved=alert.resolved
        )
        for alert in alerts
    ]

@app.post("/monitoring/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: str, current_user: dict = Depends(get_current_user)):
    """Acknowledge an alert"""
    if not monitor:
        raise HTTPException(status_code=503, detail="Monitor not initialized")
    
    success = monitor.alert_manager.acknowledge_alert(alert_id)
    
    if success:
        return {"message": f"Alert {alert_id} acknowledged"}
    else:
        raise HTTPException(status_code=404, detail="Alert not found")

@app.post("/monitoring/alerts/{alert_id}/resolve")
async def resolve_alert(alert_id: str, current_user: dict = Depends(get_current_user)):
    """Resolve an alert"""
    if not monitor:
        raise HTTPException(status_code=503, detail="Monitor not initialized")
    
    success = monitor.alert_manager.resolve_alert(alert_id)
    
    if success:
        return {"message": f"Alert {alert_id} resolved"}
    else:
        raise HTTPException(status_code=404, detail="Alert not found")

@app.get("/monitoring/metrics")
async def get_metrics(hours: int = 24, current_user: dict = Depends(get_current_user)):
    """Get metrics history"""
    if not monitor:
        raise HTTPException(status_code=503, detail="Monitor not initialized")
    
    try:
        metrics_df = monitor.export_metrics(hours)
        
        # Convert to JSON-serializable format
        metrics_data = []
        for _, row in metrics_df.iterrows():
            metrics_data.append({
                "name": row['name'],
                "value": row['value'],
                "timestamp": row['timestamp'].isoformat(),
                "type": row['type']
            })
        
        return {"metrics": metrics_data}
        
    except Exception as e:
        logger.error(f"Error getting metrics: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Configuration endpoints
@app.get("/config")
async def get_config(current_user: dict = Depends(get_current_user)):
    """Get current configuration"""
    return config

@app.post("/config/update")
async def update_config(update: ConfigUpdate, current_user: dict = Depends(get_current_user)):
    """Update configuration"""
    try:
        # Update in-memory config
        if update.section not in config:
            config[update.section] = {}
        
        config[update.section][update.key] = update.value
        
        # Save to file
        config_path = "config/config.yaml"
        with open(config_path, 'w') as f:
            yaml.dump(config, f, default_flow_style=False)
        
        logger.info(f"Configuration updated: {update.section}.{update.key} = {update.value}")
        
        return {"message": "Configuration updated successfully"}
        
    except Exception as e:
        logger.error(f"Error updating configuration: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Data endpoints
@app.get("/data/symbols")
async def get_symbols(current_user: dict = Depends(get_current_user)):
    """Get available symbols"""
    return {"symbols": config.get('market', {}).get('universe', [])}

@app.get("/data/market/{symbol}")
async def get_market_data(symbol: str, days: int = 30, current_user: dict = Depends(get_current_user)):
    """Get market data for a symbol"""
    try:
        data_pipeline = DataPipeline()
        
        end_date = datetime.now()
        start_date = end_date - timedelta(days=days)
        
        data = data_pipeline.fetch_market_data(
            [symbol], 
            start_date.strftime('%Y-%m-%d'),
            end_date.strftime('%Y-%m-%d')
        )
        
        if symbol not in data:
            raise HTTPException(status_code=404, detail="Symbol not found")
        
        df = data[symbol]
        
        # Convert to JSON-serializable format
        market_data = []
        for idx, row in df.iterrows():
            market_data.append({
                "date": idx.isoformat(),
                "open": row['open'],
                "high": row['high'],
                "low": row['low'],
                "close": row['close'],
                "volume": row['volume']
            })
        
        return {"symbol": symbol, "data": market_data}
        
    except Exception as e:
        logger.error(f"Error getting market data for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Health check
@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "version": "1.0.0"
    }

# Error handlers
@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    logger.error(f"Unhandled exception: {exc}")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"}
    )

# Main function to run the server
def run_server(host: str = "0.0.0.0", port: int = 8000, reload: bool = False):
    """Run the API server"""
    uvicorn.run(
        "api_server:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info"
    )

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Trading Bot API Server')
    parser.add_argument('--host', default='0.0.0.0', help='Host to bind to')
    parser.add_argument('--port', type=int, default=8000, help='Port to bind to')
    parser.add_argument('--reload', action='store_true', help='Enable auto-reload')
    
    args = parser.parse_args()
    
    run_server(args.host, args.port, args.reload)