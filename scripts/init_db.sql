-- Trading Bot Database Initialization Script
-- This script creates the initial database schema and tables

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_stat_statements";

-- Create schemas
CREATE SCHEMA IF NOT EXISTS trading;
CREATE SCHEMA IF NOT EXISTS monitoring;
CREATE SCHEMA IF NOT EXISTS backtest;

-- Set search path
SET search_path TO trading, public;

-- Market data table
CREATE TABLE IF NOT EXISTS trading.market_data (
    id SERIAL PRIMARY KEY,
    symbol VARCHAR(10) NOT NULL,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    open DECIMAL(12,4) NOT NULL,
    high DECIMAL(12,4) NOT NULL,
    low DECIMAL(12,4) NOT NULL,
    close DECIMAL(12,4) NOT NULL,
    volume BIGINT NOT NULL,
    adjusted_close DECIMAL(12,4),
    dividend_amount DECIMAL(10,4) DEFAULT 0,
    split_coefficient DECIMAL(10,6) DEFAULT 1,
    data_source VARCHAR(20) DEFAULT 'yfinance',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(symbol, timestamp, data_source)
);

-- Technical indicators table
CREATE TABLE IF NOT EXISTS trading.technical_indicators (
    id SERIAL PRIMARY KEY,
    symbol VARCHAR(10) NOT NULL,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    rsi_14 DECIMAL(8,4),
    bb_upper DECIMAL(12,4),
    bb_middle DECIMAL(12,4),
    bb_lower DECIMAL(12,4),
    bb_width DECIMAL(8,4),
    volatility_20d DECIMAL(8,6),
    momentum_20d DECIMAL(8,4),
    volume_sma_20 BIGINT,
    price_sma_20 DECIMAL(12,4),
    price_sma_50 DECIMAL(12,4),
    trend_strength DECIMAL(8,4),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(symbol, timestamp)
);

-- Portfolio positions table
CREATE TABLE IF NOT EXISTS trading.positions (
    id SERIAL PRIMARY KEY,
    symbol VARCHAR(10) NOT NULL,
    quantity DECIMAL(15,6) NOT NULL,
    avg_price DECIMAL(12,4) NOT NULL,
    market_value DECIMAL(15,2) NOT NULL,
    unrealized_pnl DECIMAL(15,2) NOT NULL,
    side VARCHAR(5) NOT NULL CHECK (side IN ('long', 'short')),
    entry_timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    last_updated TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    is_active BOOLEAN DEFAULT TRUE,
    strategy VARCHAR(50) DEFAULT 'momentum',
    UNIQUE(symbol, is_active) WHERE is_active = TRUE
);

-- Orders table
CREATE TABLE IF NOT EXISTS trading.orders (
    id SERIAL PRIMARY KEY,
    order_id VARCHAR(50) UNIQUE NOT NULL,
    symbol VARCHAR(10) NOT NULL,
    side VARCHAR(4) NOT NULL CHECK (side IN ('buy', 'sell')),
    order_type VARCHAR(10) NOT NULL CHECK (order_type IN ('market', 'limit', 'stop', 'stop_limit')),
    quantity DECIMAL(15,6) NOT NULL,
    price DECIMAL(12,4),
    stop_price DECIMAL(12,4),
    time_in_force VARCHAR(10) DEFAULT 'day',
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    filled_quantity DECIMAL(15,6) DEFAULT 0,
    avg_fill_price DECIMAL(12,4),
    commission DECIMAL(10,4) DEFAULT 0,
    submitted_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    filled_at TIMESTAMP WITH TIME ZONE,
    cancelled_at TIMESTAMP WITH TIME ZONE,
    strategy VARCHAR(50) DEFAULT 'momentum',
    notes TEXT
);

-- Trades table (filled orders)
CREATE TABLE IF NOT EXISTS trading.trades (
    id SERIAL PRIMARY KEY,
    trade_id VARCHAR(50) UNIQUE NOT NULL,
    order_id VARCHAR(50) NOT NULL REFERENCES trading.orders(order_id),
    symbol VARCHAR(10) NOT NULL,
    side VARCHAR(4) NOT NULL,
    quantity DECIMAL(15,6) NOT NULL,
    price DECIMAL(12,4) NOT NULL,
    commission DECIMAL(10,4) NOT NULL,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    pnl DECIMAL(15,2),
    strategy VARCHAR(50) DEFAULT 'momentum',
    execution_venue VARCHAR(20) DEFAULT 'alpaca',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Performance metrics table
CREATE TABLE IF NOT EXISTS trading.performance_metrics (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    portfolio_value DECIMAL(15,2) NOT NULL,
    cash_balance DECIMAL(15,2) NOT NULL,
    total_equity DECIMAL(15,2) NOT NULL,
    daily_pnl DECIMAL(15,2) NOT NULL,
    total_pnl DECIMAL(15,2) NOT NULL,
    total_return DECIMAL(10,6) NOT NULL,
    daily_return DECIMAL(10,6) NOT NULL,
    sharpe_ratio DECIMAL(8,4),
    sortino_ratio DECIMAL(8,4),
    max_drawdown DECIMAL(8,4),
    current_drawdown DECIMAL(8,4),
    volatility DECIMAL(8,6),
    win_rate DECIMAL(5,4),
    profit_factor DECIMAL(8,4),
    total_trades INTEGER DEFAULT 0,
    winning_trades INTEGER DEFAULT 0,
    losing_trades INTEGER DEFAULT 0,
    avg_win DECIMAL(10,4),
    avg_loss DECIMAL(10,4),
    largest_win DECIMAL(10,4),
    largest_loss DECIMAL(10,4),
    strategy VARCHAR(50) DEFAULT 'momentum',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Risk metrics table
CREATE TABLE IF NOT EXISTS trading.risk_metrics (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    portfolio_var_1d DECIMAL(10,6),
    portfolio_var_5d DECIMAL(10,6),
    portfolio_beta DECIMAL(8,4),
    portfolio_correlation DECIMAL(8,4),
    max_position_concentration DECIMAL(5,4),
    leverage DECIMAL(8,4),
    liquidity_score DECIMAL(5,4),
    stress_test_score DECIMAL(5,4),
    risk_score VARCHAR(10),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Alerts table
CREATE TABLE IF NOT EXISTS monitoring.alerts (
    id SERIAL PRIMARY KEY,
    alert_id UUID DEFAULT uuid_generate_v4(),
    severity VARCHAR(20) NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    alert_type VARCHAR(50) NOT NULL,
    message TEXT NOT NULL,
    details JSONB,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    acknowledged BOOLEAN DEFAULT FALSE,
    acknowledged_by VARCHAR(50),
    acknowledged_at TIMESTAMP WITH TIME ZONE,
    resolved BOOLEAN DEFAULT FALSE,
    resolved_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- System metrics table
CREATE TABLE IF NOT EXISTS monitoring.system_metrics (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    metric_name VARCHAR(50) NOT NULL,
    metric_value DECIMAL(15,6) NOT NULL,
    metric_type VARCHAR(20) NOT NULL,
    labels JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Backtest results table
CREATE TABLE IF NOT EXISTS backtest.backtest_runs (
    id SERIAL PRIMARY KEY,
    run_id UUID DEFAULT uuid_generate_v4(),
    strategy_name VARCHAR(50) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    initial_capital DECIMAL(15,2) NOT NULL,
    final_portfolio_value DECIMAL(15,2) NOT NULL,
    total_return DECIMAL(10,6) NOT NULL,
    sharpe_ratio DECIMAL(8,4),
    max_drawdown DECIMAL(8,4),
    win_rate DECIMAL(5,4),
    profit_factor DECIMAL(8,4),
    total_trades INTEGER,
    parameters JSONB,
    results JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Backtest trades table
CREATE TABLE IF NOT EXISTS backtest.backtest_trades (
    id SERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES backtest.backtest_runs(run_id),
    symbol VARCHAR(10) NOT NULL,
    side VARCHAR(4) NOT NULL,
    quantity DECIMAL(15,6) NOT NULL,
    price DECIMAL(12,4) NOT NULL,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    commission DECIMAL(10,4) NOT NULL,
    pnl DECIMAL(15,2),
    portfolio_value DECIMAL(15,2),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Create indexes for performance
CREATE INDEX IF NOT EXISTS idx_market_data_symbol_timestamp ON trading.market_data(symbol, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_market_data_timestamp ON trading.market_data(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_technical_indicators_symbol_timestamp ON trading.technical_indicators(symbol, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_positions_symbol_active ON trading.positions(symbol, is_active);
CREATE INDEX IF NOT EXISTS idx_orders_status ON trading.orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_symbol_timestamp ON trading.orders(symbol, submitted_at DESC);
CREATE INDEX IF NOT EXISTS idx_trades_symbol_timestamp ON trading.trades(symbol, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trading.trades(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_performance_timestamp ON trading.performance_metrics(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_risk_metrics_timestamp ON trading.risk_metrics(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_timestamp ON monitoring.alerts(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_severity ON monitoring.alerts(severity);
CREATE INDEX IF NOT EXISTS idx_system_metrics_name_timestamp ON monitoring.system_metrics(metric_name, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_backtest_runs_strategy ON backtest.backtest_runs(strategy_name, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backtest_trades_run_id ON backtest.backtest_trades(run_id, timestamp);

-- Create views for common queries
CREATE OR REPLACE VIEW trading.current_positions AS
SELECT 
    symbol,
    quantity,
    avg_price,
    market_value,
    unrealized_pnl,
    side,
    entry_timestamp,
    strategy
FROM trading.positions 
WHERE is_active = TRUE;

CREATE OR REPLACE VIEW trading.daily_performance AS
SELECT 
    DATE(timestamp) as date,
    MAX(portfolio_value) as end_portfolio_value,
    SUM(daily_pnl) as daily_pnl,
    AVG(daily_return) as daily_return,
    MAX(total_trades) as total_trades
FROM trading.performance_metrics 
GROUP BY DATE(timestamp)
ORDER BY date DESC;

CREATE OR REPLACE VIEW monitoring.recent_alerts AS
SELECT 
    alert_id,
    severity,
    alert_type,
    message,
    timestamp,
    acknowledged
FROM monitoring.alerts 
WHERE timestamp >= NOW() - INTERVAL '24 hours'
ORDER BY timestamp DESC;

-- Create functions for common calculations
CREATE OR REPLACE FUNCTION trading.calculate_portfolio_value()
RETURNS DECIMAL(15,2) AS $$
DECLARE
    total_value DECIMAL(15,2) := 0;
BEGIN
    SELECT COALESCE(SUM(market_value), 0) INTO total_value
    FROM trading.positions 
    WHERE is_active = TRUE;
    
    RETURN total_value;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION trading.calculate_daily_return(portfolio_value DECIMAL(15,2))
RETURNS DECIMAL(10,6) AS $$
DECLARE
    prev_value DECIMAL(15,2);
    daily_return DECIMAL(10,6) := 0;
BEGIN
    SELECT portfolio_value INTO prev_value
    FROM trading.performance_metrics 
    WHERE timestamp >= CURRENT_DATE - INTERVAL '1 day'
    AND timestamp < CURRENT_DATE
    ORDER BY timestamp DESC
    LIMIT 1;
    
    IF prev_value IS NOT NULL AND prev_value > 0 THEN
        daily_return := (portfolio_value - prev_value) / prev_value;
    END IF;
    
    RETURN daily_return;
END;
$$ LANGUAGE plpgsql;

-- Create triggers for automatic timestamp updates
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER update_positions_updated_at
    BEFORE UPDATE ON trading.positions
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- Grant permissions
GRANT USAGE ON SCHEMA trading TO trading_user;
GRANT USAGE ON SCHEMA monitoring TO trading_user;
GRANT USAGE ON SCHEMA backtest TO trading_user;

GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA trading TO trading_user;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA monitoring TO trading_user;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA backtest TO trading_user;

GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA trading TO trading_user;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA monitoring TO trading_user;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA backtest TO trading_user;

-- Insert initial data
INSERT INTO monitoring.system_metrics (timestamp, metric_name, metric_value, metric_type, labels)
VALUES 
    (NOW(), 'system_startup', 1, 'counter', '{"component": "database"}'),
    (NOW(), 'schema_version', 1.0, 'gauge', '{"version": "1.0.0"}');

-- Users table for authentication
CREATE TABLE IF NOT EXISTS trading.users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    first_name VARCHAR(50),
    last_name VARCHAR(50),
    is_active BOOLEAN DEFAULT true,
    is_admin BOOLEAN DEFAULT false,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    last_login TIMESTAMP WITH TIME ZONE
);

-- Create index on username and email for faster lookups
CREATE INDEX IF NOT EXISTS idx_users_username ON trading.users(username);
CREATE INDEX IF NOT EXISTS idx_users_email ON trading.users(email);

-- Log successful initialization
INSERT INTO monitoring.alerts (severity, alert_type, message, timestamp)
VALUES ('low', 'system', 'Database schema initialized successfully', NOW());

COMMIT;