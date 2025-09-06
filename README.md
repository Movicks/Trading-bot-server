# Professional Trading Bot System

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Docker](https://img.shields.io/badge/docker-ready-blue.svg)](https://www.docker.com/)

A **production-ready, risk-aware trading bot system** designed for positive expectancy and strong risk-adjusted returns. This system prioritizes robustness, proper risk management, and realistic expectations over unrealistic win rates.

## 🚨 **IMPORTANT SAFETY DISCLAIMER**

**⚠️ A 90% win rate is unrealistic and often indicates overfitting or survivorship bias.**

**Focus on:**
- ✅ **Positive expectancy** (average win > average loss × win rate)
- ✅ **Risk-adjusted returns** (Sharpe ratio, Sortino ratio)
- ✅ **Robust performance** across different market regimes
- ✅ **Proper risk management** with stop-losses and position sizing

**Always start with paper trading and thoroughly test before using real capital.**

## 🏗️ **System Architecture**

This trading bot follows a **modular microservices architecture** with the following components:

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Data Pipeline │    │  Strategy Engine│    │ Execution Engine│
│                 │    │                 │    │                 │
│ • Yahoo Finance │    │ • Momentum      │    │ • Alpaca API    │
│ • Data Cleaning │    │ • ML Features   │    │ • Order Mgmt    │
│ • Validation    │    │ • Risk Scoring  │    │ • Fill Tracking │
└─────────────────┘    └─────────────────┘    └─────────────────┘
         │                       │                       │
         └───────────────────────┼───────────────────────┘
                                 │
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│  Risk Manager   │    │  Trading Bot    │    │   Monitoring    │
│                 │    │   (Main Loop)   │    │                 │
│ • Position Risk │    │                 │    │ • Prometheus    │
│ • Portfolio VaR │    │ • Event Loop    │    │ • Grafana       │
│ • Stress Tests  │    │ • Coordination  │    │ • Alerts        │
└─────────────────┘    └─────────────────┘    └─────────────────┘
```

## 📊 **Strategy Overview**

**Market & Timeframe:** Daily US Equities (S&P 500 universe)

**Strategy Archetype:** Momentum/Trend Following with ML Enhancement

**Key Features:**
- **Multi-factor momentum** (price, volume, volatility)
- **Technical indicators** (RSI, Bollinger Bands, trend strength)
- **Optional ML model** (Random Forest with time series CV)
- **Volatility targeting** for position sizing
- **Dynamic stop-loss/take-profit** based on volatility

## 🚀 **Quick Start**

### Prerequisites

- **Python 3.11+**
- **Docker & Docker Compose**
- **PostgreSQL** (via Docker)
- **Redis** (via Docker)
- **Alpaca Trading Account** (for paper/live trading)

### 1. Clone and Setup

```bash
# Clone the repository
git clone <your-repo-url>
cd trading_bot

# Run automated setup
python setup.py
```

### 2. Configure Environment

```bash
# Copy environment template
cp .env.example .env

# Edit .env with your configuration
nano .env  # or your preferred editor
```

**Required Configuration:**
```env
# Alpaca API (get from alpaca.markets)
ALPACA_API_KEY=your_api_key_here
ALPACA_SECRET_KEY=your_secret_key_here
ALPACA_BASE_URL=https://paper-api.alpaca.markets  # Paper trading

# Database passwords
POSTGRES_PASSWORD=your_secure_password
REDIS_PASSWORD=your_secure_password

# API security
API_SECRET_KEY=your_very_secure_jwt_secret_key_here
```

### 3. Start Services

```bash
# Start all services with Docker Compose
docker-compose up -d

# Check service status
docker-compose ps
```

### 4. Run Initial Backtest

```bash
# Run validation backtest
python src/trading_bot.py --mode backtest --start-date 2023-01-01 --end-date 2023-12-31

# View results
open http://localhost:8000  # Web dashboard
```

### 5. Start Paper Trading

```bash
# Start paper trading mode
python src/trading_bot.py --mode live --paper-trading

# Monitor via dashboard
open http://localhost:8000
```

## 📁 **Project Structure**

```
trading_bot/
├── src/                          # Source code
│   ├── data/
│   │   └── data_pipeline.py      # Data ingestion & cleaning
│   ├── strategies/
│   │   └── momentum_strategy.py  # Trading strategy
│   ├── backtesting/
│   │   └── backtest_engine.py    # Event-driven backtesting
│   ├── execution/
│   │   └── execution_engine.py   # Broker connectivity
│   ├── risk/
│   │   └── risk_manager.py       # Risk management
│   ├── monitoring/
│   │   └── monitor.py            # Real-time monitoring
│   ├── api/
│   │   └── api_server.py         # REST API
│   └── trading_bot.py            # Main orchestrator
├── config/
│   └── config.yaml               # Configuration
├── web/
│   └── index.html                # Web dashboard
├── monitoring/                   # Monitoring configs
│   ├── prometheus.yml
│   └── grafana/
├── scripts/                      # Utility scripts
├── data/                         # Data storage
├── logs/                         # Log files
├── backups/                      # Backup storage
├── requirements.txt              # Python dependencies
├── docker-compose.yml            # Service orchestration
├── Dockerfile                    # Container definition
├── .env.example                  # Environment template
└── README.md                     # This file
```

## 🔧 **Configuration**

### Main Configuration (`config/config.yaml`)

```yaml
market:
  universe: "sp500"              # Stock universe
  timezone: "America/New_York"   # Market timezone
  
strategy:
  lookback_days: 20              # Momentum lookback
  rebalance_frequency: "daily"   # Rebalancing frequency
  min_volume: 1000000            # Minimum daily volume
  
risk:
  max_daily_loss_pct: 2.0        # Daily loss limit
  max_position_size_pct: 10.0    # Max position size
  volatility_target: 0.15        # Target portfolio volatility
  stop_loss_pct: 5.0             # Stop loss percentage
```

### Environment Variables (`.env`)

See `.env.example` for all available configuration options.

## 📈 **Usage Examples**

### Backtesting

```bash
# Basic backtest
python src/trading_bot.py --mode backtest

# Custom date range
python src/trading_bot.py --mode backtest --start-date 2022-01-01 --end-date 2023-12-31

# Walk-forward analysis
python src/trading_bot.py --mode backtest --walk-forward --window-months 6

# Stress testing
python src/trading_bot.py --mode backtest --stress-test
```

### Live Trading

```bash
# Paper trading (recommended first)
python src/trading_bot.py --mode live --paper-trading

# Live trading (use with caution)
python src/trading_bot.py --mode live

# Dry run (no actual trades)
python src/trading_bot.py --mode live --dry-run
```

### API Usage

```python
import requests

# Get portfolio status
response = requests.get('http://localhost:8000/api/portfolio')
portfolio = response.json()

# Submit manual order
order_data = {
    'symbol': 'AAPL',
    'side': 'buy',
    'quantity': 10,
    'order_type': 'market'
}
response = requests.post('http://localhost:8000/api/orders', json=order_data)
```

## 📊 **Monitoring & Dashboards**

### Web Dashboard
- **URL:** http://localhost:8000
- **Features:** Portfolio overview, performance metrics, risk monitoring

### Grafana Dashboard
- **URL:** http://localhost:3000
- **Login:** admin / admin123 (change in production)
- **Features:** Advanced metrics, custom charts, alerting

### Prometheus Metrics
- **URL:** http://localhost:9090
- **Features:** Raw metrics, custom queries, alerting rules

### Log Analysis (ELK Stack)
- **Kibana URL:** http://localhost:5601
- **Features:** Log aggregation, search, visualization

## ⚠️ **Risk Management**

### Built-in Risk Controls

1. **Daily Loss Limits**
   - Automatic trading halt if daily loss exceeds threshold
   - Configurable percentage of portfolio value

2. **Position Size Limits**
   - Maximum position size as percentage of portfolio
   - Concentration risk management

3. **Volatility-Based Stops**
   - Dynamic stop-loss based on recent volatility
   - Adaptive take-profit levels

4. **Stress Testing**
   - Regular portfolio stress tests
   - Scenario analysis for tail events

5. **Real-time Monitoring**
   - Continuous risk metric calculation
   - Automated alerts for risk threshold breaches

### Risk Metrics Tracked

- **Value at Risk (VaR)** - 1%, 5% confidence levels
- **Maximum Drawdown** - Peak-to-trough decline
- **Sharpe Ratio** - Risk-adjusted returns
- **Sortino Ratio** - Downside risk-adjusted returns
- **Beta** - Market correlation
- **Correlation Matrix** - Position correlations

## 🧪 **Testing & Validation**

### Backtesting Features

- **Event-driven simulation** - Realistic order execution
- **Transaction costs** - Commissions, slippage, spread
- **Walk-forward analysis** - Out-of-sample validation
- **Purged K-fold CV** - Proper time series validation
- **Monte Carlo simulation** - Robustness testing

### Paper Trading Protocol

1. **Minimum 4-12 weeks** of paper trading
2. **Compare vs benchmark** (SPY buy-and-hold)
3. **Monitor all risk metrics** in real-time
4. **Document edge cases** and system behavior
5. **Gradual capital allocation** if moving to live trading

## 🚀 **Deployment**

### Development Environment

```bash
# Start development services
docker-compose -f docker-compose.dev.yml up

# Run with hot reload
python src/trading_bot.py --mode live --paper-trading --debug
```

### Production Deployment

```bash
# Production deployment
docker-compose -f docker-compose.prod.yml up -d

# Enable SSL/TLS
# Configure nginx with SSL certificates
# Set up monitoring alerts
# Configure backup schedules
```

### Cloud Deployment (AWS/GCP/Azure)

1. **Container Registry** - Push images to ECR/GCR/ACR
2. **Orchestration** - Use ECS/GKE/AKS for container management
3. **Database** - Use managed PostgreSQL (RDS/Cloud SQL/Azure DB)
4. **Monitoring** - Integrate with CloudWatch/Stackdriver/Azure Monitor
5. **Secrets** - Use AWS Secrets Manager/GCP Secret Manager/Azure Key Vault

## 📝 **Logging & Debugging**

### Log Levels

- **DEBUG** - Detailed execution information
- **INFO** - General operational messages
- **WARNING** - Important notices (risk alerts)
- **ERROR** - Error conditions
- **CRITICAL** - System failures

### Log Locations

- **Application logs** - `logs/trading_bot.log`
- **Performance logs** - `logs/performance.log`
- **Risk logs** - `logs/risk.log`
- **Execution logs** - `logs/execution.log`

### Debugging Tips

```bash
# Enable debug logging
export LOG_LEVEL=DEBUG

# Monitor logs in real-time
tail -f logs/trading_bot.log

# Search for specific events
grep "ERROR" logs/*.log

# Check system health
curl http://localhost:8000/health
```

## 🔒 **Security Best Practices**

### API Security
- **JWT authentication** for API access
- **Rate limiting** to prevent abuse
- **HTTPS only** in production
- **CORS configuration** for web dashboard

### Secrets Management
- **Environment variables** for sensitive data
- **No hardcoded credentials** in code
- **Encrypted storage** for API keys
- **Regular key rotation**

### Network Security
- **Firewall rules** for database access
- **VPN/bastion host** for production access
- **Network segmentation** between services
- **Regular security updates**

## 🔧 **Troubleshooting**

### Common Issues

#### Database Connection Errors
```bash
# Check PostgreSQL status
docker-compose ps postgres

# View database logs
docker-compose logs postgres

# Test connection
psql -h localhost -U trading_user -d trading_bot
```

#### API Connection Issues
```bash
# Check Alpaca API connectivity
curl -H "APCA-API-KEY-ID: $ALPACA_API_KEY" \
     -H "APCA-API-SECRET-KEY: $ALPACA_SECRET_KEY" \
     https://paper-api.alpaca.markets/v2/account
```

#### Performance Issues
```bash
# Monitor system resources
docker stats

# Check memory usage
free -h

# Monitor disk space
df -h
```

### Getting Help

1. **Check logs** - Always start with log files
2. **Verify configuration** - Ensure .env and config.yaml are correct
3. **Test components** - Use individual component tests
4. **Monitor dashboard** - Check system health metrics
5. **Community support** - Open GitHub issues for bugs

## 📚 **Performance Expectations**

### Realistic Targets

- **Win Rate:** 45-55% (not 90%!)
- **Sharpe Ratio:** 1.0-2.0
- **Maximum Drawdown:** <15%
- **Annual Return:** 8-20% (after costs)
- **Volatility:** 10-20%

### Key Performance Indicators

1. **Expectancy** = (Avg Win × Win Rate) - (Avg Loss × Loss Rate)
2. **Profit Factor** = Gross Profit / Gross Loss
3. **Risk-Adjusted Return** = Return / Volatility
4. **Information Ratio** = Excess Return / Tracking Error

## 🤝 **Contributing**

We welcome contributions! Please see our contributing guidelines:

1. **Fork the repository**
2. **Create feature branch** (`git checkout -b feature/amazing-feature`)
3. **Add tests** for new functionality
4. **Ensure all tests pass** (`pytest`)
5. **Submit pull request**

### Development Setup

```bash
# Install development dependencies
pip install -r requirements-dev.txt

# Run tests
pytest tests/

# Run linting
flake8 src/
black src/

# Type checking
mypy src/
```

## 📄 **License**

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## ⚖️ **Legal Disclaimer**

**This software is for educational and research purposes only.**

- **No financial advice** - This is not investment advice
- **Use at your own risk** - Trading involves substantial risk of loss
- **No guarantees** - Past performance does not guarantee future results
- **Regulatory compliance** - Ensure compliance with local regulations
- **Professional advice** - Consult with financial professionals before trading

**The authors and contributors are not responsible for any financial losses incurred through the use of this software.**

---

## 📞 **Support**

For support and questions:

- **Documentation:** This README and inline code comments
- **Issues:** GitHub Issues for bug reports and feature requests
- **Discussions:** GitHub Discussions for general questions
- **Security:** Email security@yourcompany.com for security issues

---

**Remember: Focus on positive expectancy and risk management, not unrealistic win rates!** 🎯