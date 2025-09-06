"""Data Pipeline Module

Handles market data ingestion, validation, cleaning, and storage.
Ensures no lookahead bias and proper corporate action adjustments.
"""

import pandas as pd
import numpy as np
import yfinance as yf
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
import logging
from dataclasses import dataclass
import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import create_engine, text
import redis
import yaml

logger = logging.getLogger(__name__)

@dataclass
class DataQuality:
    """Data quality metrics"""
    missing_data_pct: float
    outlier_count: int
    duplicate_count: int
    gaps_count: int
    is_valid: bool

class DataPipeline:
    """Production-ready data pipeline with validation and storage"""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.data_config = self.config['data']
        self.db_config = self.config['database']
        
        # Initialize storage
        self.data_path = Path(self.data_config['data_path'])
        self.data_path.mkdir(parents=True, exist_ok=True)
        
        # Database connections
        self._init_database()
        self._init_redis()
        
        # Data validation parameters
        self.max_price_change = 0.20  # 20% max daily price change
        self.min_volume_ratio = 0.1   # 10% of average volume
        
    def _init_database(self):
        """Initialize PostgreSQL connection"""
        db_url = f"postgresql://{self.db_config['postgres']['username']}:" \
                f"{self.db_config['postgres']['password']}@" \
                f"{self.db_config['postgres']['host']}:" \
                f"{self.db_config['postgres']['port']}/" \
                f"{self.db_config['postgres']['database']}"
        
        try:
            self.engine = create_engine(db_url)
            logger.info("Database connection established")
        except Exception as e:
            logger.warning(f"Database connection failed: {e}. Using file storage only.")
            self.engine = None
    
    def _init_redis(self):
        """Initialize Redis connection for caching"""
        try:
            self.redis_client = redis.Redis(
                host=self.db_config['redis']['host'],
                port=self.db_config['redis']['port'],
                db=self.db_config['redis']['db'],
                password=self.db_config['redis'].get('password'),
                decode_responses=True
            )
            self.redis_client.ping()
            logger.info("Redis connection established")
        except Exception as e:
            logger.warning(f"Redis connection failed: {e}. Caching disabled.")
            self.redis_client = None
    
    def fetch_market_data(self, 
                         symbols: List[str], 
                         start_date: str, 
                         end_date: str,
                         force_refresh: bool = False) -> Dict[str, pd.DataFrame]:
        """Fetch market data with caching and validation"""
        
        data = {}
        
        for symbol in symbols:
            logger.info(f"Fetching data for {symbol}")
            
            # Check cache first
            cache_key = f"market_data:{symbol}:{start_date}:{end_date}"
            if not force_refresh and self.redis_client:
                cached_data = self._get_cached_data(cache_key)
                if cached_data is not None:
                    data[symbol] = cached_data
                    continue
            
            # Fetch from source
            try:
                ticker = yf.Ticker(symbol)
                df = ticker.history(
                    start=start_date,
                    end=end_date,
                    auto_adjust=self.data_config['adjust_splits'],
                    actions=True  # Include dividends and splits
                )
                
                if df.empty:
                    logger.warning(f"No data found for {symbol}")
                    continue
                
                # Clean and validate data
                df = self._clean_data(df, symbol)
                quality = self._validate_data(df, symbol)
                
                if not quality.is_valid:
                    logger.warning(f"Data quality issues for {symbol}: {quality}")
                    continue
                
                # Store data
                self._store_data(df, symbol)
                
                # Cache data
                if self.redis_client:
                    self._cache_data(cache_key, df)
                
                data[symbol] = df
                
            except Exception as e:
                logger.error(f"Failed to fetch data for {symbol}: {e}")
                continue
        
        return data
    
    def _clean_data(self, df: pd.DataFrame, symbol: str) -> pd.DataFrame:
        """Clean market data"""
        
        # Remove duplicates
        df = df[~df.index.duplicated(keep='first')]
        
        # Sort by date
        df = df.sort_index()
        
        # Handle missing values
        if df.isnull().any().any():
            logger.warning(f"Missing values found in {symbol}, forward filling")
            df = df.fillna(method='ffill').fillna(method='bfill')
        
        # Add derived columns
        df['Returns'] = df['Close'].pct_change()
        df['Log_Returns'] = np.log(df['Close'] / df['Close'].shift(1))
        df['Volume_MA'] = df['Volume'].rolling(20).mean()
        df['Price_MA'] = df['Close'].rolling(20).mean()
        df['Volatility'] = df['Returns'].rolling(20).std() * np.sqrt(252)
        
        # Calculate technical indicators
        df['RSI'] = self._calculate_rsi(df['Close'])
        df['BB_Upper'], df['BB_Lower'] = self._calculate_bollinger_bands(df['Close'])
        
        return df
    
    def _validate_data(self, df: pd.DataFrame, symbol: str) -> DataQuality:
        """Validate data quality"""
        
        # Check for missing data
        missing_pct = df.isnull().sum().sum() / (len(df) * len(df.columns))
        
        # Check for outliers (extreme price movements)
        returns = df['Returns'].dropna()
        outliers = returns[abs(returns) > self.max_price_change]
        
        # Check for duplicates
        duplicates = df.index.duplicated().sum()
        
        # Check for gaps (missing trading days)
        expected_days = pd.bdate_range(df.index.min(), df.index.max())
        actual_days = df.index.intersection(expected_days)
        gaps = len(expected_days) - len(actual_days)
        
        # Check volume anomalies
        if 'Volume_MA' in df.columns:
            low_volume = df[df['Volume'] < df['Volume_MA'] * self.min_volume_ratio]
        else:
            low_volume = pd.DataFrame()
        
        # Determine if data is valid
        is_valid = (
            missing_pct < 0.05 and  # Less than 5% missing
            len(outliers) < len(returns) * 0.01 and  # Less than 1% outliers
            duplicates == 0 and
            gaps < len(expected_days) * 0.05  # Less than 5% gaps
        )
        
        quality = DataQuality(
            missing_data_pct=missing_pct,
            outlier_count=len(outliers),
            duplicate_count=duplicates,
            gaps_count=gaps,
            is_valid=is_valid
        )
        
        logger.info(f"Data quality for {symbol}: {quality}")
        return quality
    
    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> pd.Series:
        """Calculate RSI indicator"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        return rsi
    
    def _calculate_bollinger_bands(self, prices: pd.Series, period: int = 20, std: float = 2) -> Tuple[pd.Series, pd.Series]:
        """Calculate Bollinger Bands"""
        ma = prices.rolling(period).mean()
        rolling_std = prices.rolling(period).std()
        upper = ma + (rolling_std * std)
        lower = ma - (rolling_std * std)
        return upper, lower
    
    def _store_data(self, df: pd.DataFrame, symbol: str):
        """Store data in both file and database"""
        
        # Store as Parquet file
        file_path = self.data_path / f"{symbol}.parquet"
        df.to_parquet(file_path, compression='snappy')
        
        # Store in database if available
        if self.engine:
            try:
                df.to_sql(
                    f"market_data_{symbol.lower()}",
                    self.engine,
                    if_exists='replace',
                    index=True,
                    method='multi'
                )
                logger.info(f"Data stored in database for {symbol}")
            except Exception as e:
                logger.error(f"Failed to store data in database for {symbol}: {e}")
    
    def _cache_data(self, cache_key: str, df: pd.DataFrame):
        """Cache data in Redis"""
        try:
            # Convert to JSON for caching
            data_json = df.to_json(orient='index', date_format='iso')
            self.redis_client.setex(
                cache_key, 
                self.data_config['cache_ttl'], 
                data_json
            )
        except Exception as e:
            logger.error(f"Failed to cache data: {e}")
    
    def _get_cached_data(self, cache_key: str) -> Optional[pd.DataFrame]:
        """Retrieve cached data from Redis"""
        try:
            cached_json = self.redis_client.get(cache_key)
            if cached_json:
                df = pd.read_json(cached_json, orient='index')
                df.index = pd.to_datetime(df.index)
                logger.info(f"Retrieved cached data for {cache_key}")
                return df
        except Exception as e:
            logger.error(f"Failed to retrieve cached data: {e}")
        return None
    
    def load_data(self, symbol: str, start_date: str = None, end_date: str = None) -> pd.DataFrame:
        """Load data from storage"""
        
        # Try loading from file first
        file_path = self.data_path / f"{symbol}.parquet"
        
        if file_path.exists():
            df = pd.read_parquet(file_path)
            
            # Filter by date range if specified
            if start_date:
                df = df[df.index >= start_date]
            if end_date:
                df = df[df.index <= end_date]
            
            return df
        
        # Try loading from database
        if self.engine:
            try:
                query = f"SELECT * FROM market_data_{symbol.lower()}"
                if start_date or end_date:
                    conditions = []
                    if start_date:
                        conditions.append(f"index >= '{start_date}'")
                    if end_date:
                        conditions.append(f"index <= '{end_date}'")
                    query += " WHERE " + " AND ".join(conditions)
                
                df = pd.read_sql(query, self.engine, index_col='index')
                df.index = pd.to_datetime(df.index)
                return df
            except Exception as e:
                logger.error(f"Failed to load data from database: {e}")
        
        raise FileNotFoundError(f"No data found for {symbol}")
    
    def get_corporate_actions(self, symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
        """Get corporate actions (splits, dividends) for a symbol"""
        try:
            ticker = yf.Ticker(symbol)
            
            # Get splits
            splits = ticker.splits
            if not splits.empty:
                splits = splits[(splits.index >= start_date) & (splits.index <= end_date)]
            
            # Get dividends
            dividends = ticker.dividends
            if not dividends.empty:
                dividends = dividends[(dividends.index >= start_date) & (dividends.index <= end_date)]
            
            # Combine into single DataFrame
            actions = pd.DataFrame(index=pd.DatetimeIndex([]))
            
            if not splits.empty:
                actions = pd.concat([actions, splits.to_frame('Split_Ratio')])
            
            if not dividends.empty:
                actions = pd.concat([actions, dividends.to_frame('Dividend')])
            
            actions = actions.sort_index()
            return actions
            
        except Exception as e:
            logger.error(f"Failed to get corporate actions for {symbol}: {e}")
            return pd.DataFrame()
    
    def update_data(self, symbols: List[str], days_back: int = 5):
        """Update data with recent market data"""
        end_date = datetime.now().strftime('%Y-%m-%d')
        start_date = (datetime.now() - timedelta(days=days_back)).strftime('%Y-%m-%d')
        
        logger.info(f"Updating data for {len(symbols)} symbols from {start_date} to {end_date}")
        
        updated_data = self.fetch_market_data(symbols, start_date, end_date, force_refresh=True)
        
        return updated_data