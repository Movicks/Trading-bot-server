"""Execution Engine

Handles broker connectivity, order execution, and trade management.
Supports multiple brokers with smart order routing and slippage awareness.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
import logging
import asyncio
import aiohttp
import time
import json
from abc import ABC, abstractmethod
import yaml
import alpaca_trade_api as tradeapi
from alpaca_trade_api.rest import TimeFrame

logger = logging.getLogger(__name__)

class OrderStatus(Enum):
    PENDING = "pending"
    SUBMITTED = "submitted"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"

class OrderType(Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"
    IOC = "ioc"
    FOK = "fok"

class OrderSide(Enum):
    BUY = "buy"
    SELL = "sell"

@dataclass
class Order:
    """Order representation"""
    symbol: str
    side: OrderSide
    quantity: float
    order_type: OrderType
    price: Optional[float] = None
    stop_price: Optional[float] = None
    time_in_force: str = "day"
    order_id: str = field(default_factory=lambda: f"order_{int(time.time() * 1000)}")
    broker_order_id: Optional[str] = None
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: float = 0.0
    avg_fill_price: Optional[float] = None
    commission: float = 0.0
    timestamp: datetime = field(default_factory=datetime.now)
    last_update: datetime = field(default_factory=datetime.now)
    retry_count: int = 0
    error_message: Optional[str] = None

@dataclass
class Fill:
    """Trade fill representation"""
    order_id: str
    symbol: str
    side: OrderSide
    quantity: float
    price: float
    timestamp: datetime
    commission: float = 0.0
    fill_id: str = field(default_factory=lambda: f"fill_{int(time.time() * 1000)}")

@dataclass
class Position:
    """Position representation"""
    symbol: str
    quantity: float
    avg_price: float
    market_value: float
    unrealized_pnl: float
    side: str  # 'long' or 'short'

class BrokerInterface(ABC):
    """Abstract broker interface"""
    
    @abstractmethod
    async def submit_order(self, order: Order) -> bool:
        """Submit order to broker"""
        pass
    
    @abstractmethod
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel order"""
        pass
    
    @abstractmethod
    async def get_order_status(self, order_id: str) -> Optional[Order]:
        """Get order status"""
        pass
    
    @abstractmethod
    async def get_positions(self) -> List[Position]:
        """Get current positions"""
        pass
    
    @abstractmethod
    async def get_account_info(self) -> Dict[str, Any]:
        """Get account information"""
        pass

class AlpacaBroker(BrokerInterface):
    """Alpaca broker implementation"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.api_key = config.get('api_key', 'your_api_key')
        self.secret_key = config.get('secret_key', 'your_secret_key')
        self.base_url = config.get('base_url', 'https://paper-api.alpaca.markets')
        
        # Initialize Alpaca API
        try:
            self.api = tradeapi.REST(
                self.api_key,
                self.secret_key,
                self.base_url,
                api_version='v2'
            )
            logger.info("Alpaca broker initialized")
        except Exception as e:
            logger.error(f"Failed to initialize Alpaca broker: {e}")
            self.api = None
    
    async def submit_order(self, order: Order) -> bool:
        """Submit order to Alpaca"""
        if not self.api:
            logger.error("Alpaca API not initialized")
            return False
        
        try:
            # Convert order to Alpaca format
            alpaca_order = {
                'symbol': order.symbol,
                'qty': abs(order.quantity),
                'side': order.side.value,
                'type': order.order_type.value,
                'time_in_force': order.time_in_force
            }
            
            if order.price is not None:
                alpaca_order['limit_price'] = order.price
            
            if order.stop_price is not None:
                alpaca_order['stop_price'] = order.stop_price
            
            # Submit order
            response = self.api.submit_order(**alpaca_order)
            
            # Update order with broker response
            order.broker_order_id = response.id
            order.status = OrderStatus.SUBMITTED
            order.last_update = datetime.now()
            
            logger.info(f"Order submitted to Alpaca: {order.order_id} -> {response.id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to submit order to Alpaca: {e}")
            order.error_message = str(e)
            order.status = OrderStatus.REJECTED
            return False
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel order in Alpaca"""
        if not self.api:
            return False
        
        try:
            self.api.cancel_order(order_id)
            logger.info(f"Order cancelled in Alpaca: {order_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to cancel order in Alpaca: {e}")
            return False
    
    async def get_order_status(self, broker_order_id: str) -> Optional[Dict]:
        """Get order status from Alpaca"""
        if not self.api:
            return None
        
        try:
            order = self.api.get_order(broker_order_id)
            return {
                'status': order.status,
                'filled_qty': float(order.filled_qty or 0),
                'filled_avg_price': float(order.filled_avg_price or 0)
            }
        except Exception as e:
            logger.error(f"Failed to get order status from Alpaca: {e}")
            return None
    
    async def get_positions(self) -> List[Position]:
        """Get positions from Alpaca"""
        if not self.api:
            return []
        
        try:
            alpaca_positions = self.api.list_positions()
            positions = []
            
            for pos in alpaca_positions:
                position = Position(
                    symbol=pos.symbol,
                    quantity=float(pos.qty),
                    avg_price=float(pos.avg_cost),
                    market_value=float(pos.market_value),
                    unrealized_pnl=float(pos.unrealized_pl),
                    side='long' if float(pos.qty) > 0 else 'short'
                )
                positions.append(position)
            
            return positions
            
        except Exception as e:
            logger.error(f"Failed to get positions from Alpaca: {e}")
            return []
    
    async def get_account_info(self) -> Dict[str, Any]:
        """Get account info from Alpaca"""
        if not self.api:
            return {}
        
        try:
            account = self.api.get_account()
            return {
                'buying_power': float(account.buying_power),
                'cash': float(account.cash),
                'portfolio_value': float(account.portfolio_value),
                'equity': float(account.equity),
                'day_trade_count': int(account.daytrade_count)
            }
        except Exception as e:
            logger.error(f"Failed to get account info from Alpaca: {e}")
            return {}

class PaperBroker(BrokerInterface):
    """Paper trading broker for testing"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.orders: Dict[str, Order] = {}
        self.positions: Dict[str, Position] = {}
        self.account_balance = config.get('initial_balance', 100000)
        self.commission_rate = config.get('commission_rate', 0.001)
        
        logger.info("Paper broker initialized")
    
    async def submit_order(self, order: Order) -> bool:
        """Submit order to paper broker"""
        try:
            order.broker_order_id = order.order_id
            order.status = OrderStatus.SUBMITTED
            order.last_update = datetime.now()
            
            self.orders[order.order_id] = order
            
            # Simulate immediate fill for market orders
            if order.order_type == OrderType.MARKET:
                await self._simulate_fill(order)
            
            logger.info(f"Order submitted to paper broker: {order.order_id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to submit order to paper broker: {e}")
            order.error_message = str(e)
            order.status = OrderStatus.REJECTED
            return False
    
    async def _simulate_fill(self, order: Order):
        """Simulate order fill"""
        # Simple simulation - assume immediate fill at current price
        fill_price = order.price if order.price else 100.0  # Mock price
        
        order.filled_quantity = order.quantity
        order.avg_fill_price = fill_price
        order.status = OrderStatus.FILLED
        order.commission = abs(order.quantity * fill_price * self.commission_rate)
        order.last_update = datetime.now()
        
        # Update positions
        self._update_position(order)
        
        logger.info(f"Order filled in paper broker: {order.order_id}")
    
    def _update_position(self, order: Order):
        """Update position after fill"""
        symbol = order.symbol
        
        if symbol not in self.positions:
            self.positions[symbol] = Position(
                symbol=symbol,
                quantity=0,
                avg_price=0,
                market_value=0,
                unrealized_pnl=0,
                side='long'
            )
        
        position = self.positions[symbol]
        
        if order.side == OrderSide.BUY:
            new_quantity = position.quantity + order.filled_quantity
            if new_quantity != 0:
                position.avg_price = ((position.quantity * position.avg_price) + 
                                    (order.filled_quantity * order.avg_fill_price)) / new_quantity
            position.quantity = new_quantity
        else:  # SELL
            position.quantity -= order.filled_quantity
        
        position.side = 'long' if position.quantity > 0 else 'short' if position.quantity < 0 else 'flat'
        position.market_value = position.quantity * order.avg_fill_price
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel order in paper broker"""
        if order_id in self.orders:
            order = self.orders[order_id]
            if order.status in [OrderStatus.PENDING, OrderStatus.SUBMITTED]:
                order.status = OrderStatus.CANCELLED
                order.last_update = datetime.now()
                logger.info(f"Order cancelled in paper broker: {order_id}")
                return True
        return False
    
    async def get_order_status(self, order_id: str) -> Optional[Dict]:
        """Get order status from paper broker"""
        if order_id in self.orders:
            order = self.orders[order_id]
            return {
                'status': order.status.value,
                'filled_qty': order.filled_quantity,
                'filled_avg_price': order.avg_fill_price or 0
            }
        return None
    
    async def get_positions(self) -> List[Position]:
        """Get positions from paper broker"""
        return list(self.positions.values())
    
    async def get_account_info(self) -> Dict[str, Any]:
        """Get account info from paper broker"""
        total_value = self.account_balance
        for position in self.positions.values():
            total_value += position.market_value
        
        return {
            'buying_power': self.account_balance,
            'cash': self.account_balance,
            'portfolio_value': total_value,
            'equity': total_value,
            'day_trade_count': 0
        }

class ExecutionEngine:
    """Main execution engine with smart order routing"""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.execution_config = self.config['execution']
        
        # Initialize broker
        self.broker = self._initialize_broker()
        
        # Order management
        self.active_orders: Dict[str, Order] = {}
        self.order_history: List[Order] = []
        self.fills: List[Fill] = []
        
        # Execution parameters
        self.max_retry_attempts = self.execution_config.get('retry_attempts', 3)
        self.timeout_seconds = self.execution_config.get('timeout_seconds', 30)
        self.limit_offset = self.execution_config.get('limit_offset', 0.001)
        
        # Monitoring
        self.last_heartbeat = datetime.now()
        self.connection_status = "disconnected"
        
        logger.info("Execution engine initialized")
    
    def _initialize_broker(self) -> BrokerInterface:
        """Initialize broker based on configuration"""
        broker_type = self.execution_config.get('broker', 'paper')
        
        if broker_type == 'alpaca':
            return AlpacaBroker(self.execution_config.get('alpaca', {}))
        elif broker_type == 'paper':
            return PaperBroker(self.execution_config.get('paper', {}))
        else:
            logger.warning(f"Unknown broker type: {broker_type}. Using paper broker.")
            return PaperBroker({})
    
    async def submit_order(self, order: Order) -> bool:
        """Submit order with retry logic"""
        logger.info(f"Submitting order: {order.symbol} {order.side.value} {order.quantity}")
        
        # Add to active orders
        self.active_orders[order.order_id] = order
        
        # Submit to broker with retry
        success = False
        for attempt in range(self.max_retry_attempts):
            try:
                success = await self.broker.submit_order(order)
                if success:
                    break
                
                order.retry_count += 1
                if attempt < self.max_retry_attempts - 1:
                    await asyncio.sleep(1)  # Wait before retry
                    
            except Exception as e:
                logger.error(f"Order submission attempt {attempt + 1} failed: {e}")
                order.error_message = str(e)
        
        if not success:
            order.status = OrderStatus.REJECTED
            logger.error(f"Order submission failed after {self.max_retry_attempts} attempts")
        
        return success
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel order"""
        if order_id not in self.active_orders:
            logger.warning(f"Order not found for cancellation: {order_id}")
            return False
        
        order = self.active_orders[order_id]
        
        if order.broker_order_id:
            success = await self.broker.cancel_order(order.broker_order_id)
            if success:
                order.status = OrderStatus.CANCELLED
                order.last_update = datetime.now()
                logger.info(f"Order cancelled: {order_id}")
            return success
        
        return False
    
    async def update_order_statuses(self):
        """Update status of all active orders"""
        for order_id, order in list(self.active_orders.items()):
            if order.status in [OrderStatus.SUBMITTED, OrderStatus.PARTIALLY_FILLED]:
                try:
                    status_info = await self.broker.get_order_status(order.broker_order_id)
                    if status_info:
                        self._update_order_from_broker(order, status_info)
                        
                        # Move completed orders to history
                        if order.status in [OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED]:
                            self.order_history.append(order)
                            del self.active_orders[order_id]
                            
                except Exception as e:
                    logger.error(f"Failed to update order status for {order_id}: {e}")
    
    def _update_order_from_broker(self, order: Order, status_info: Dict):
        """Update order from broker status information"""
        broker_status = status_info.get('status', '').lower()
        
        # Map broker status to internal status
        status_mapping = {
            'new': OrderStatus.SUBMITTED,
            'accepted': OrderStatus.SUBMITTED,
            'partially_filled': OrderStatus.PARTIALLY_FILLED,
            'filled': OrderStatus.FILLED,
            'cancelled': OrderStatus.CANCELLED,
            'rejected': OrderStatus.REJECTED,
            'expired': OrderStatus.EXPIRED
        }
        
        if broker_status in status_mapping:
            order.status = status_mapping[broker_status]
        
        # Update fill information
        filled_qty = status_info.get('filled_qty', 0)
        if filled_qty > order.filled_quantity:
            # New fill
            fill_qty = filled_qty - order.filled_quantity
            fill_price = status_info.get('filled_avg_price', 0)
            
            fill = Fill(
                order_id=order.order_id,
                symbol=order.symbol,
                side=order.side,
                quantity=fill_qty,
                price=fill_price,
                timestamp=datetime.now()
            )
            
            self.fills.append(fill)
            order.filled_quantity = filled_qty
            order.avg_fill_price = fill_price
        
        order.last_update = datetime.now()
    
    async def get_positions(self) -> List[Position]:
        """Get current positions from broker"""
        try:
            return await self.broker.get_positions()
        except Exception as e:
            logger.error(f"Failed to get positions: {e}")
            return []
    
    async def get_account_info(self) -> Dict[str, Any]:
        """Get account information from broker"""
        try:
            return await self.broker.get_account_info()
        except Exception as e:
            logger.error(f"Failed to get account info: {e}")
            return {}
    
    def calculate_limit_price(self, symbol: str, side: OrderSide, market_price: float) -> float:
        """Calculate limit price with offset"""
        if side == OrderSide.BUY:
            return market_price * (1 - self.limit_offset)
        else:
            return market_price * (1 + self.limit_offset)
    
    def get_order_statistics(self) -> Dict[str, Any]:
        """Get order execution statistics"""
        all_orders = self.order_history + list(self.active_orders.values())
        
        if not all_orders:
            return {}
        
        filled_orders = [o for o in all_orders if o.status == OrderStatus.FILLED]
        
        stats = {
            'total_orders': len(all_orders),
            'filled_orders': len(filled_orders),
            'cancelled_orders': len([o for o in all_orders if o.status == OrderStatus.CANCELLED]),
            'rejected_orders': len([o for o in all_orders if o.status == OrderStatus.REJECTED]),
            'fill_rate': len(filled_orders) / len(all_orders) if all_orders else 0,
            'avg_fill_time': 0,  # Would calculate from timestamps
            'total_commission': sum(o.commission for o in filled_orders),
            'active_orders': len(self.active_orders)
        }
        
        return stats
    
    async def monitor_connection(self):
        """Monitor broker connection"""
        try:
            account_info = await self.broker.get_account_info()
            if account_info:
                self.connection_status = "connected"
                self.last_heartbeat = datetime.now()
            else:
                self.connection_status = "disconnected"
        except Exception as e:
            logger.error(f"Connection monitoring failed: {e}")
            self.connection_status = "error"
    
    async def emergency_cancel_all(self):
        """Emergency cancellation of all active orders"""
        logger.warning("Emergency cancellation of all active orders")
        
        cancel_tasks = []
        for order_id in list(self.active_orders.keys()):
            task = asyncio.create_task(self.cancel_order(order_id))
            cancel_tasks.append(task)
        
        if cancel_tasks:
            await asyncio.gather(*cancel_tasks, return_exceptions=True)
        
        logger.info(f"Emergency cancellation completed. {len(cancel_tasks)} orders processed.")
    
    def get_execution_summary(self) -> Dict[str, Any]:
        """Get comprehensive execution summary"""
        return {
            'connection_status': self.connection_status,
            'last_heartbeat': self.last_heartbeat,
            'active_orders': len(self.active_orders),
            'order_statistics': self.get_order_statistics(),
            'recent_fills': len([f for f in self.fills if f.timestamp > datetime.now() - timedelta(hours=1)]),
            'broker_type': type(self.broker).__name__
        }