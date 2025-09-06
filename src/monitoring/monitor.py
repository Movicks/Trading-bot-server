"""Monitoring and Alerting System

Provides real-time monitoring of trading bot performance, risk metrics,
and system health with alerting capabilities.
"""

import asyncio
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any, Callable
from datetime import datetime, timedelta
import logging
import json
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import requests
from dataclasses import dataclass, asdict
from enum import Enum
import yaml
from pathlib import Path
import sqlite3
import threading
from collections import deque
import time

logger = logging.getLogger(__name__)

class AlertSeverity(Enum):
    """Alert severity levels"""
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
    EMERGENCY = "emergency"

class MetricType(Enum):
    """Types of metrics to monitor"""
    PERFORMANCE = "performance"
    RISK = "risk"
    SYSTEM = "system"
    EXECUTION = "execution"

@dataclass
class Alert:
    """Alert data structure"""
    id: str
    timestamp: datetime
    severity: AlertSeverity
    metric_type: MetricType
    title: str
    message: str
    value: Optional[float] = None
    threshold: Optional[float] = None
    acknowledged: bool = False
    resolved: bool = False
    metadata: Optional[Dict] = None

@dataclass
class Metric:
    """Metric data structure"""
    name: str
    value: float
    timestamp: datetime
    metric_type: MetricType
    tags: Optional[Dict[str, str]] = None

class MetricCollector:
    """Collects and stores metrics"""
    
    def __init__(self, max_history: int = 10000):
        self.metrics: Dict[str, deque] = {}
        self.max_history = max_history
        self.lock = threading.Lock()
    
    def add_metric(self, metric: Metric):
        """Add a metric to the collection"""
        with self.lock:
            if metric.name not in self.metrics:
                self.metrics[metric.name] = deque(maxlen=self.max_history)
            
            self.metrics[metric.name].append(metric)
    
    def get_latest(self, metric_name: str) -> Optional[Metric]:
        """Get the latest value for a metric"""
        with self.lock:
            if metric_name in self.metrics and self.metrics[metric_name]:
                return self.metrics[metric_name][-1]
            return None
    
    def get_history(self, metric_name: str, hours: int = 24) -> List[Metric]:
        """Get metric history for specified hours"""
        with self.lock:
            if metric_name not in self.metrics:
                return []
            
            cutoff_time = datetime.now() - timedelta(hours=hours)
            return [m for m in self.metrics[metric_name] if m.timestamp >= cutoff_time]
    
    def get_all_latest(self) -> Dict[str, Metric]:
        """Get latest values for all metrics"""
        with self.lock:
            return {name: metrics[-1] for name, metrics in self.metrics.items() if metrics}

class AlertManager:
    """Manages alerts and notifications"""
    
    def __init__(self, config: Dict):
        self.config = config
        self.alerts: Dict[str, Alert] = {}
        self.alert_history: deque = deque(maxlen=1000)
        self.notification_config = config.get('monitoring', {}).get('alerts', {})
        self.lock = threading.Lock()
        
        # Setup database for alert persistence
        self.db_path = Path('./data/monitoring/alerts.db')
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_database()
    
    def _init_database(self):
        """Initialize SQLite database for alerts"""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT,
                    severity TEXT,
                    metric_type TEXT,
                    title TEXT,
                    message TEXT,
                    value REAL,
                    threshold REAL,
                    acknowledged INTEGER,
                    resolved INTEGER,
                    metadata TEXT
                )
            """)
    
    def create_alert(self, 
                    severity: AlertSeverity,
                    metric_type: MetricType,
                    title: str,
                    message: str,
                    value: Optional[float] = None,
                    threshold: Optional[float] = None,
                    metadata: Optional[Dict] = None) -> Alert:
        """Create a new alert"""
        
        alert_id = f"{metric_type.value}_{int(time.time() * 1000)}"
        
        alert = Alert(
            id=alert_id,
            timestamp=datetime.now(),
            severity=severity,
            metric_type=metric_type,
            title=title,
            message=message,
            value=value,
            threshold=threshold,
            metadata=metadata or {}
        )
        
        with self.lock:
            self.alerts[alert_id] = alert
            self.alert_history.append(alert)
        
        # Persist to database
        self._save_alert(alert)
        
        # Send notifications
        asyncio.create_task(self._send_notifications(alert))
        
        logger.warning(f"Alert created: {alert.title} - {alert.message}")
        
        return alert
    
    def _save_alert(self, alert: Alert):
        """Save alert to database"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO alerts 
                    (id, timestamp, severity, metric_type, title, message, 
                     value, threshold, acknowledged, resolved, metadata)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    alert.id,
                    alert.timestamp.isoformat(),
                    alert.severity.value,
                    alert.metric_type.value,
                    alert.title,
                    alert.message,
                    alert.value,
                    alert.threshold,
                    int(alert.acknowledged),
                    int(alert.resolved),
                    json.dumps(alert.metadata)
                ))
        except Exception as e:
            logger.error(f"Failed to save alert to database: {e}")
    
    async def _send_notifications(self, alert: Alert):
        """Send alert notifications"""
        try:
            # Email notification
            if self.notification_config.get('email', {}).get('enabled', False):
                await self._send_email_alert(alert)
            
            # Slack notification
            if self.notification_config.get('slack', {}).get('enabled', False):
                await self._send_slack_alert(alert)
            
            # Webhook notification
            if self.notification_config.get('webhook', {}).get('enabled', False):
                await self._send_webhook_alert(alert)
                
        except Exception as e:
            logger.error(f"Failed to send notifications for alert {alert.id}: {e}")
    
    async def _send_email_alert(self, alert: Alert):
        """Send email alert"""
        email_config = self.notification_config['email']
        
        # Only send email for critical and emergency alerts
        if alert.severity not in [AlertSeverity.CRITICAL, AlertSeverity.EMERGENCY]:
            return
        
        try:
            msg = MIMEMultipart()
            msg['From'] = email_config['from']
            msg['To'] = ', '.join(email_config['to'])
            msg['Subject'] = f"Trading Bot Alert: {alert.title}"
            
            body = f"""
            Alert Details:
            
            Severity: {alert.severity.value.upper()}
            Type: {alert.metric_type.value}
            Time: {alert.timestamp}
            
            Message: {alert.message}
            
            Value: {alert.value}
            Threshold: {alert.threshold}
            
            Alert ID: {alert.id}
            """
            
            msg.attach(MIMEText(body, 'plain'))
            
            server = smtplib.SMTP(email_config['smtp_server'], email_config['smtp_port'])
            server.starttls()
            server.login(email_config['username'], email_config['password'])
            server.send_message(msg)
            server.quit()
            
            logger.info(f"Email alert sent for {alert.id}")
            
        except Exception as e:
            logger.error(f"Failed to send email alert: {e}")
    
    async def _send_slack_alert(self, alert: Alert):
        """Send Slack alert"""
        slack_config = self.notification_config['slack']
        
        try:
            color_map = {
                AlertSeverity.INFO: "good",
                AlertSeverity.WARNING: "warning",
                AlertSeverity.CRITICAL: "danger",
                AlertSeverity.EMERGENCY: "danger"
            }
            
            payload = {
                "attachments": [{
                    "color": color_map.get(alert.severity, "warning"),
                    "title": f"Trading Bot Alert: {alert.title}",
                    "text": alert.message,
                    "fields": [
                        {"title": "Severity", "value": alert.severity.value.upper(), "short": True},
                        {"title": "Type", "value": alert.metric_type.value, "short": True},
                        {"title": "Value", "value": str(alert.value), "short": True},
                        {"title": "Threshold", "value": str(alert.threshold), "short": True},
                        {"title": "Time", "value": alert.timestamp.strftime('%Y-%m-%d %H:%M:%S'), "short": False}
                    ],
                    "footer": f"Alert ID: {alert.id}"
                }]
            }
            
            response = requests.post(slack_config['webhook_url'], json=payload)
            response.raise_for_status()
            
            logger.info(f"Slack alert sent for {alert.id}")
            
        except Exception as e:
            logger.error(f"Failed to send Slack alert: {e}")
    
    async def _send_webhook_alert(self, alert: Alert):
        """Send webhook alert"""
        webhook_config = self.notification_config['webhook']
        
        try:
            payload = {
                "alert": asdict(alert),
                "timestamp": alert.timestamp.isoformat()
            }
            
            response = requests.post(
                webhook_config['url'],
                json=payload,
                headers=webhook_config.get('headers', {}),
                timeout=10
            )
            response.raise_for_status()
            
            logger.info(f"Webhook alert sent for {alert.id}")
            
        except Exception as e:
            logger.error(f"Failed to send webhook alert: {e}")
    
    def acknowledge_alert(self, alert_id: str) -> bool:
        """Acknowledge an alert"""
        with self.lock:
            if alert_id in self.alerts:
                self.alerts[alert_id].acknowledged = True
                self._save_alert(self.alerts[alert_id])
                logger.info(f"Alert {alert_id} acknowledged")
                return True
            return False
    
    def resolve_alert(self, alert_id: str) -> bool:
        """Resolve an alert"""
        with self.lock:
            if alert_id in self.alerts:
                self.alerts[alert_id].resolved = True
                self._save_alert(self.alerts[alert_id])
                logger.info(f"Alert {alert_id} resolved")
                return True
            return False
    
    def get_active_alerts(self) -> List[Alert]:
        """Get all active (unresolved) alerts"""
        with self.lock:
            return [alert for alert in self.alerts.values() if not alert.resolved]
    
    def get_alert_summary(self) -> Dict[str, int]:
        """Get summary of alerts by severity"""
        active_alerts = self.get_active_alerts()
        
        summary = {
            "total": len(active_alerts),
            "info": 0,
            "warning": 0,
            "critical": 0,
            "emergency": 0
        }
        
        for alert in active_alerts:
            summary[alert.severity.value] += 1
        
        return summary

class ThresholdMonitor:
    """Monitors metrics against thresholds and generates alerts"""
    
    def __init__(self, alert_manager: AlertManager):
        self.alert_manager = alert_manager
        self.thresholds: Dict[str, Dict] = {}
        self.last_alert_times: Dict[str, datetime] = {}
        self.cooldown_period = timedelta(minutes=5)  # Prevent alert spam
    
    def add_threshold(self, 
                     metric_name: str,
                     threshold_value: float,
                     comparison: str,  # 'gt', 'lt', 'eq'
                     severity: AlertSeverity,
                     metric_type: MetricType,
                     title: str,
                     message_template: str):
        """Add a threshold monitor"""
        
        self.thresholds[metric_name] = {
            'threshold': threshold_value,
            'comparison': comparison,
            'severity': severity,
            'metric_type': metric_type,
            'title': title,
            'message_template': message_template
        }
    
    def check_metric(self, metric: Metric):
        """Check metric against thresholds"""
        if metric.name not in self.thresholds:
            return
        
        threshold_config = self.thresholds[metric.name]
        threshold_value = threshold_config['threshold']
        comparison = threshold_config['comparison']
        
        # Check if threshold is breached
        breached = False
        if comparison == 'gt' and metric.value > threshold_value:
            breached = True
        elif comparison == 'lt' and metric.value < threshold_value:
            breached = True
        elif comparison == 'eq' and abs(metric.value - threshold_value) < 1e-6:
            breached = True
        
        if breached:
            # Check cooldown to prevent spam
            last_alert = self.last_alert_times.get(metric.name)
            if last_alert and datetime.now() - last_alert < self.cooldown_period:
                return
            
            # Create alert
            message = threshold_config['message_template'].format(
                value=metric.value,
                threshold=threshold_value,
                metric_name=metric.name
            )
            
            self.alert_manager.create_alert(
                severity=threshold_config['severity'],
                metric_type=threshold_config['metric_type'],
                title=threshold_config['title'],
                message=message,
                value=metric.value,
                threshold=threshold_value,
                metadata={'metric_name': metric.name}
            )
            
            self.last_alert_times[metric.name] = datetime.now()

class PerformanceMonitor:
    """Monitors trading performance metrics"""
    
    def __init__(self, metric_collector: MetricCollector):
        self.metric_collector = metric_collector
    
    def update_portfolio_metrics(self, portfolio_value: float, daily_pnl: float, 
                               positions: int, cash: float):
        """Update portfolio performance metrics"""
        timestamp = datetime.now()
        
        metrics = [
            Metric('portfolio_value', portfolio_value, timestamp, MetricType.PERFORMANCE),
            Metric('daily_pnl', daily_pnl, timestamp, MetricType.PERFORMANCE),
            Metric('active_positions', positions, timestamp, MetricType.PERFORMANCE),
            Metric('cash_balance', cash, timestamp, MetricType.PERFORMANCE)
        ]
        
        for metric in metrics:
            self.metric_collector.add_metric(metric)
    
    def update_trade_metrics(self, win_rate: float, profit_factor: float, 
                           avg_win: float, avg_loss: float, total_trades: int):
        """Update trade performance metrics"""
        timestamp = datetime.now()
        
        metrics = [
            Metric('win_rate', win_rate, timestamp, MetricType.PERFORMANCE),
            Metric('profit_factor', profit_factor, timestamp, MetricType.PERFORMANCE),
            Metric('avg_win', avg_win, timestamp, MetricType.PERFORMANCE),
            Metric('avg_loss', avg_loss, timestamp, MetricType.PERFORMANCE),
            Metric('total_trades', total_trades, timestamp, MetricType.PERFORMANCE)
        ]
        
        for metric in metrics:
            self.metric_collector.add_metric(metric)
    
    def calculate_sharpe_ratio(self, returns: List[float], risk_free_rate: float = 0.02) -> float:
        """Calculate Sharpe ratio"""
        if not returns or len(returns) < 2:
            return 0.0
        
        returns_array = np.array(returns)
        excess_returns = returns_array - risk_free_rate / 252  # Daily risk-free rate
        
        if np.std(excess_returns) == 0:
            return 0.0
        
        return np.mean(excess_returns) / np.std(excess_returns) * np.sqrt(252)
    
    def calculate_max_drawdown(self, equity_curve: List[float]) -> float:
        """Calculate maximum drawdown"""
        if not equity_curve:
            return 0.0
        
        peak = equity_curve[0]
        max_dd = 0.0
        
        for value in equity_curve:
            if value > peak:
                peak = value
            
            drawdown = (peak - value) / peak
            max_dd = max(max_dd, drawdown)
        
        return max_dd

class SystemMonitor:
    """Monitors system health metrics"""
    
    def __init__(self, metric_collector: MetricCollector):
        self.metric_collector = metric_collector
    
    def update_system_metrics(self, error_count: int, connection_status: bool,
                            data_freshness: float, execution_latency: float):
        """Update system health metrics"""
        timestamp = datetime.now()
        
        metrics = [
            Metric('error_count', error_count, timestamp, MetricType.SYSTEM),
            Metric('connection_status', 1.0 if connection_status else 0.0, timestamp, MetricType.SYSTEM),
            Metric('data_freshness_minutes', data_freshness, timestamp, MetricType.SYSTEM),
            Metric('execution_latency_ms', execution_latency, timestamp, MetricType.SYSTEM)
        ]
        
        for metric in metrics:
            self.metric_collector.add_metric(metric)

class Monitor:
    """Main monitoring system"""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        # Load configuration
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        # Initialize components
        self.metric_collector = MetricCollector()
        self.alert_manager = AlertManager(self.config)
        self.threshold_monitor = ThresholdMonitor(self.alert_manager)
        self.performance_monitor = PerformanceMonitor(self.metric_collector)
        self.system_monitor = SystemMonitor(self.metric_collector)
        
        # Setup default thresholds
        self._setup_default_thresholds()
        
        # Monitoring state
        self.is_running = False
        self.monitoring_task = None
        
        logger.info("Monitor initialized")
    
    def _setup_default_thresholds(self):
        """Setup default monitoring thresholds"""
        # Performance thresholds
        self.threshold_monitor.add_threshold(
            'daily_pnl', -1000.0, 'lt', AlertSeverity.CRITICAL, MetricType.PERFORMANCE,
            'Daily Loss Limit', 'Daily P&L has reached ${value:.2f}, below threshold of ${threshold:.2f}'
        )
        
        self.threshold_monitor.add_threshold(
            'win_rate', 0.2, 'lt', AlertSeverity.WARNING, MetricType.PERFORMANCE,
            'Low Win Rate', 'Win rate has dropped to {value:.2%}, below threshold of {threshold:.2%}'
        )
        
        # Risk thresholds
        self.threshold_monitor.add_threshold(
            'portfolio_drawdown', 0.1, 'gt', AlertSeverity.CRITICAL, MetricType.RISK,
            'High Drawdown', 'Portfolio drawdown is {value:.2%}, above threshold of {threshold:.2%}'
        )
        
        # System thresholds
        self.threshold_monitor.add_threshold(
            'error_count', 10, 'gt', AlertSeverity.WARNING, MetricType.SYSTEM,
            'High Error Count', 'Error count has reached {value}, above threshold of {threshold}'
        )
        
        self.threshold_monitor.add_threshold(
            'connection_status', 0.5, 'lt', AlertSeverity.CRITICAL, MetricType.SYSTEM,
            'Connection Issues', 'Connection status is poor: {value}'
        )
        
        self.threshold_monitor.add_threshold(
            'data_freshness_minutes', 10, 'gt', AlertSeverity.WARNING, MetricType.SYSTEM,
            'Stale Data', 'Data is {value:.1f} minutes old, above threshold of {threshold} minutes'
        )
    
    async def start_monitoring(self):
        """Start the monitoring system"""
        if self.is_running:
            logger.warning("Monitor is already running")
            return
        
        self.is_running = True
        self.monitoring_task = asyncio.create_task(self._monitoring_loop())
        logger.info("Monitor started")
    
    async def stop_monitoring(self):
        """Stop the monitoring system"""
        self.is_running = False
        if self.monitoring_task:
            self.monitoring_task.cancel()
            try:
                await self.monitoring_task
            except asyncio.CancelledError:
                pass
        logger.info("Monitor stopped")
    
    async def _monitoring_loop(self):
        """Main monitoring loop"""
        while self.is_running:
            try:
                # Check all metrics against thresholds
                latest_metrics = self.metric_collector.get_all_latest()
                
                for metric in latest_metrics.values():
                    self.threshold_monitor.check_metric(metric)
                
                # Sleep for monitoring interval
                await asyncio.sleep(30)  # Check every 30 seconds
                
            except Exception as e:
                logger.error(f"Error in monitoring loop: {e}")
                await asyncio.sleep(60)  # Wait longer on error
    
    def update_from_trading_bot(self, bot_status: Dict[str, Any]):
        """Update metrics from trading bot status"""
        # Update performance metrics
        self.performance_monitor.update_portfolio_metrics(
            portfolio_value=bot_status.get('portfolio_value', 0),
            daily_pnl=bot_status.get('daily_pnl', 0),
            positions=bot_status.get('active_positions', 0),
            cash=bot_status.get('cash_balance', 0)
        )
        
        # Update system metrics
        last_update = bot_status.get('last_data_update')
        data_freshness = 0
        if last_update:
            data_freshness = (datetime.now() - last_update).total_seconds() / 60
        
        self.system_monitor.update_system_metrics(
            error_count=bot_status.get('error_count', 0),
            connection_status=not bot_status.get('kill_switch_active', False),
            data_freshness=data_freshness,
            execution_latency=bot_status.get('execution_latency', 0)
        )
    
    def get_dashboard_data(self) -> Dict[str, Any]:
        """Get data for monitoring dashboard"""
        latest_metrics = self.metric_collector.get_all_latest()
        active_alerts = self.alert_manager.get_active_alerts()
        alert_summary = self.alert_manager.get_alert_summary()
        
        return {
            'metrics': {name: {
                'value': metric.value,
                'timestamp': metric.timestamp.isoformat(),
                'type': metric.metric_type.value
            } for name, metric in latest_metrics.items()},
            'alerts': {
                'active': [asdict(alert) for alert in active_alerts[-10:]],  # Last 10 alerts
                'summary': alert_summary
            },
            'system_status': {
                'monitoring_active': self.is_running,
                'last_update': datetime.now().isoformat()
            }
        }
    
    def export_metrics(self, hours: int = 24) -> pd.DataFrame:
        """Export metrics to DataFrame"""
        all_metrics = []
        
        for metric_name in self.metric_collector.metrics.keys():
            history = self.metric_collector.get_history(metric_name, hours)
            for metric in history:
                all_metrics.append({
                    'name': metric.name,
                    'value': metric.value,
                    'timestamp': metric.timestamp,
                    'type': metric.metric_type.value,
                    'tags': json.dumps(metric.tags) if metric.tags else None
                })
        
        return pd.DataFrame(all_metrics)

# Example usage and testing
if __name__ == "__main__":
    async def test_monitor():
        monitor = Monitor()
        
        # Start monitoring
        await monitor.start_monitoring()
        
        # Simulate some metrics
        for i in range(10):
            # Simulate trading bot status
            bot_status = {
                'portfolio_value': 100000 + i * 1000,
                'daily_pnl': -500 + i * 100,  # Will trigger alert initially
                'active_positions': 5,
                'cash_balance': 50000,
                'error_count': i,
                'kill_switch_active': False,
                'last_data_update': datetime.now() - timedelta(minutes=i),
                'execution_latency': 50 + i * 10
            }
            
            monitor.update_from_trading_bot(bot_status)
            
            await asyncio.sleep(2)
        
        # Get dashboard data
        dashboard = monitor.get_dashboard_data()
        print("Dashboard data:", json.dumps(dashboard, indent=2, default=str))
        
        # Stop monitoring
        await monitor.stop_monitoring()
    
    asyncio.run(test_monitor())