#!/usr/bin/env python3
"""
Trading Bot Backup Service

Automated backup service for the trading bot system.
Handles database backups, data archival, and system maintenance.
"""

import os
import sys
import time
import shutil
import logging
import schedule
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional
import psycopg2
import boto3
import tarfile
import gzip
from dotenv import load_dotenv

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('/app/logs/backup.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class BackupService:
    """Automated backup service for trading bot data."""
    
    def __init__(self):
        # Load environment variables
        load_dotenv()
        
        self.backup_dir = Path('/app/backups')
        self.data_dir = Path('/app/data')
        self.logs_dir = Path('/app/logs')
        
        # Database configuration
        self.db_config = {
            'host': os.getenv('POSTGRES_HOST', 'localhost'),
            'port': os.getenv('POSTGRES_PORT', '5432'),
            'database': os.getenv('POSTGRES_DB', 'trading_bot'),
            'user': os.getenv('POSTGRES_USER', 'trading_user'),
            'password': os.getenv('POSTGRES_PASSWORD', '')
        }
        
        # Backup configuration
        self.retention_days = int(os.getenv('BACKUP_RETENTION_DAYS', '30'))
        self.s3_enabled = os.getenv('BACKUP_S3_BUCKET') is not None
        
        if self.s3_enabled:
            self.s3_client = boto3.client(
                's3',
                aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
                aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'),
                region_name=os.getenv('BACKUP_S3_REGION', 'us-east-1')
            )
            self.s3_bucket = os.getenv('BACKUP_S3_BUCKET')
        
        # Ensure backup directory exists
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info("Backup service initialized")
    
    def create_database_backup(self) -> Optional[Path]:
        """Create a PostgreSQL database backup."""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_file = self.backup_dir / f'database_backup_{timestamp}.sql.gz'
        
        try:
            logger.info(f"Creating database backup: {backup_file}")
            
            # Create pg_dump command
            dump_cmd = [
                'pg_dump',
                f"--host={self.db_config['host']}",
                f"--port={self.db_config['port']}",
                f"--username={self.db_config['user']}",
                f"--dbname={self.db_config['database']}",
                '--verbose',
                '--clean',
                '--no-owner',
                '--no-privileges',
                '--format=custom'
            ]
            
            # Set password environment variable
            env = os.environ.copy()
            env['PGPASSWORD'] = self.db_config['password']
            
            # Execute pg_dump and compress
            with gzip.open(backup_file, 'wb') as f:
                process = subprocess.run(
                    dump_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=env,
                    check=True
                )
                f.write(process.stdout)
            
            logger.info(f"Database backup created successfully: {backup_file}")
            return backup_file
            
        except subprocess.CalledProcessError as e:
            logger.error(f"Database backup failed: {e}")
            logger.error(f"Error output: {e.stderr.decode()}")
            return None
        except Exception as e:
            logger.error(f"Database backup failed: {e}")
            return None
    
    def create_data_backup(self) -> Optional[Path]:
        """Create a backup of data files."""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_file = self.backup_dir / f'data_backup_{timestamp}.tar.gz'
        
        try:
            logger.info(f"Creating data backup: {backup_file}")
            
            with tarfile.open(backup_file, 'w:gz') as tar:
                # Backup market data
                if (self.data_dir / 'market_data').exists():
                    tar.add(self.data_dir / 'market_data', arcname='market_data')
                
                # Backup performance data
                if (self.data_dir / 'performance').exists():
                    tar.add(self.data_dir / 'performance', arcname='performance')
                
                # Backup models
                if (self.data_dir / 'models').exists():
                    tar.add(self.data_dir / 'models', arcname='models')
                
                # Backup configuration
                config_dir = Path('/app/config')
                if config_dir.exists():
                    tar.add(config_dir, arcname='config')
            
            logger.info(f"Data backup created successfully: {backup_file}")
            return backup_file
            
        except Exception as e:
            logger.error(f"Data backup failed: {e}")
            return None
    
    def create_logs_backup(self) -> Optional[Path]:
        """Create a backup of log files."""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_file = self.backup_dir / f'logs_backup_{timestamp}.tar.gz'
        
        try:
            logger.info(f"Creating logs backup: {backup_file}")
            
            with tarfile.open(backup_file, 'w:gz') as tar:
                if self.logs_dir.exists():
                    # Only backup logs older than 1 hour to avoid conflicts
                    cutoff_time = datetime.now() - timedelta(hours=1)
                    
                    for log_file in self.logs_dir.glob('*.log*'):
                        if log_file.stat().st_mtime < cutoff_time.timestamp():
                            tar.add(log_file, arcname=f'logs/{log_file.name}')
            
            logger.info(f"Logs backup created successfully: {backup_file}")
            return backup_file
            
        except Exception as e:
            logger.error(f"Logs backup failed: {e}")
            return None
    
    def upload_to_s3(self, backup_file: Path) -> bool:
        """Upload backup file to S3."""
        if not self.s3_enabled:
            return True
        
        try:
            s3_key = f"trading_bot_backups/{backup_file.name}"
            
            logger.info(f"Uploading {backup_file} to S3: s3://{self.s3_bucket}/{s3_key}")
            
            self.s3_client.upload_file(
                str(backup_file),
                self.s3_bucket,
                s3_key,
                ExtraArgs={
                    'ServerSideEncryption': 'AES256',
                    'StorageClass': 'STANDARD_IA'
                }
            )
            
            logger.info(f"Successfully uploaded to S3: {s3_key}")
            return True
            
        except Exception as e:
            logger.error(f"S3 upload failed: {e}")
            return False
    
    def cleanup_old_backups(self) -> None:
        """Remove old backup files based on retention policy."""
        try:
            cutoff_date = datetime.now() - timedelta(days=self.retention_days)
            
            logger.info(f"Cleaning up backups older than {cutoff_date}")
            
            removed_count = 0
            for backup_file in self.backup_dir.glob('*_backup_*.{sql.gz,tar.gz}'):
                file_time = datetime.fromtimestamp(backup_file.stat().st_mtime)
                
                if file_time < cutoff_date:
                    backup_file.unlink()
                    removed_count += 1
                    logger.info(f"Removed old backup: {backup_file}")
            
            logger.info(f"Cleanup completed. Removed {removed_count} old backup files")
            
        except Exception as e:
            logger.error(f"Backup cleanup failed: {e}")
    
    def cleanup_s3_backups(self) -> None:
        """Remove old backup files from S3."""
        if not self.s3_enabled:
            return
        
        try:
            cutoff_date = datetime.now() - timedelta(days=self.retention_days)
            
            logger.info(f"Cleaning up S3 backups older than {cutoff_date}")
            
            response = self.s3_client.list_objects_v2(
                Bucket=self.s3_bucket,
                Prefix='trading_bot_backups/'
            )
            
            removed_count = 0
            if 'Contents' in response:
                for obj in response['Contents']:
                    if obj['LastModified'].replace(tzinfo=None) < cutoff_date:
                        self.s3_client.delete_object(
                            Bucket=self.s3_bucket,
                            Key=obj['Key']
                        )
                        removed_count += 1
                        logger.info(f"Removed old S3 backup: {obj['Key']}")
            
            logger.info(f"S3 cleanup completed. Removed {removed_count} old backup files")
            
        except Exception as e:
            logger.error(f"S3 backup cleanup failed: {e}")
    
    def verify_backup_integrity(self, backup_file: Path) -> bool:
        """Verify backup file integrity."""
        try:
            if backup_file.suffix == '.gz':
                # Test gzip file
                with gzip.open(backup_file, 'rb') as f:
                    f.read(1024)  # Read first 1KB to test
            elif backup_file.suffix == '.tar.gz' or backup_file.name.endswith('.tar.gz'):
                # Test tar.gz file
                with tarfile.open(backup_file, 'r:gz') as tar:
                    tar.getnames()  # List contents to test
            
            logger.info(f"Backup integrity verified: {backup_file}")
            return True
            
        except Exception as e:
            logger.error(f"Backup integrity check failed for {backup_file}: {e}")
            return False
    
    def create_full_backup(self) -> Dict[str, bool]:
        """Create a complete system backup."""
        logger.info("Starting full system backup")
        
        results = {
            'database': False,
            'data': False,
            'logs': False,
            's3_upload': False
        }
        
        # Create database backup
        db_backup = self.create_database_backup()
        if db_backup and self.verify_backup_integrity(db_backup):
            results['database'] = True
            if self.s3_enabled:
                results['s3_upload'] = self.upload_to_s3(db_backup)
        
        # Create data backup
        data_backup = self.create_data_backup()
        if data_backup and self.verify_backup_integrity(data_backup):
            results['data'] = True
            if self.s3_enabled:
                self.upload_to_s3(data_backup)
        
        # Create logs backup
        logs_backup = self.create_logs_backup()
        if logs_backup and self.verify_backup_integrity(logs_backup):
            results['logs'] = True
            if self.s3_enabled:
                self.upload_to_s3(logs_backup)
        
        # Cleanup old backups
        self.cleanup_old_backups()
        if self.s3_enabled:
            self.cleanup_s3_backups()
        
        logger.info(f"Full backup completed. Results: {results}")
        return results
    
    def get_backup_status(self) -> Dict:
        """Get backup service status and statistics."""
        try:
            backup_files = list(self.backup_dir.glob('*_backup_*'))
            
            total_size = sum(f.stat().st_size for f in backup_files)
            
            latest_backups = {
                'database': None,
                'data': None,
                'logs': None
            }
            
            for backup_type in latest_backups.keys():
                matching_files = [f for f in backup_files if f.name.startswith(f'{backup_type}_backup_')]
                if matching_files:
                    latest_backups[backup_type] = max(matching_files, key=lambda x: x.stat().st_mtime)
            
            return {
                'total_backups': len(backup_files),
                'total_size_mb': round(total_size / (1024 * 1024), 2),
                'latest_backups': {
                    k: {
                        'file': v.name if v else None,
                        'timestamp': datetime.fromtimestamp(v.stat().st_mtime).isoformat() if v else None,
                        'size_mb': round(v.stat().st_size / (1024 * 1024), 2) if v else None
                    } for k, v in latest_backups.items()
                },
                's3_enabled': self.s3_enabled,
                'retention_days': self.retention_days
            }
            
        except Exception as e:
            logger.error(f"Failed to get backup status: {e}")
            return {'error': str(e)}
    
    def run_scheduled_backup(self) -> None:
        """Run scheduled backup job."""
        logger.info("Running scheduled backup")
        
        try:
            results = self.create_full_backup()
            
            # Log results to database if possible
            try:
                conn = psycopg2.connect(**self.db_config)
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO monitoring.system_metrics 
                        (timestamp, metric_name, metric_value, metric_type, labels)
                        VALUES (NOW(), 'backup_success', %s, 'gauge', %s)
                        """,
                        (1 if all(results.values()) else 0, {'results': results})
                    )
                    conn.commit()
                conn.close()
            except Exception as e:
                logger.warning(f"Failed to log backup results to database: {e}")
            
        except Exception as e:
            logger.error(f"Scheduled backup failed: {e}")
    
    def start_scheduler(self) -> None:
        """Start the backup scheduler."""
        # Get schedule from environment or default to daily at 2 AM
        backup_schedule = os.getenv('BACKUP_SCHEDULE', '0 2 * * *')
        
        # Parse cron-like schedule (simplified)
        if backup_schedule == '0 2 * * *':  # Daily at 2 AM
            schedule.every().day.at("02:00").do(self.run_scheduled_backup)
        elif backup_schedule.startswith('0 */'):  # Every N hours
            hours = int(backup_schedule.split()[1].replace('*/', ''))
            schedule.every(hours).hours.do(self.run_scheduled_backup)
        else:
            # Default to daily
            schedule.every().day.at("02:00").do(self.run_scheduled_backup)
        
        logger.info(f"Backup scheduler started with schedule: {backup_schedule}")
        
        # Run initial backup
        self.run_scheduled_backup()
        
        # Keep running
        while True:
            schedule.run_pending()
            time.sleep(60)  # Check every minute

def main():
    """Main function."""
    logger.info("Starting Trading Bot Backup Service")
    
    try:
        backup_service = BackupService()
        
        # Check if running as one-time backup or scheduler
        if len(sys.argv) > 1 and sys.argv[1] == '--once':
            logger.info("Running one-time backup")
            results = backup_service.create_full_backup()
            logger.info(f"Backup completed with results: {results}")
        else:
            logger.info("Starting backup scheduler")
            backup_service.start_scheduler()
            
    except KeyboardInterrupt:
        logger.info("Backup service stopped by user")
    except Exception as e:
        logger.error(f"Backup service failed: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()