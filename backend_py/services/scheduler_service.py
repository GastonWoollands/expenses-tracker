"""
Scheduler service for automatic fixed expenses application
"""

from typing import Optional
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import logging
import os
from config.settings import APP_TIMEZONE, local_now
from services.fixed_expense_service import FixedExpenseService

logger = logging.getLogger(__name__)

class SchedulerService:
    """Service for scheduling background jobs"""
    
    def __init__(self):
        self.scheduler: Optional[AsyncIOScheduler] = None
        self.fixed_expense_service = FixedExpenseService()
        self.enabled = os.getenv("AUTO_APPLY_FIXED_EXPENSES", "true").lower() == "true"
        self.schedule_hour = int(os.getenv("FIXED_EXPENSES_SCHEDULE_HOUR", "2"))
        self.schedule_minute = int(os.getenv("FIXED_EXPENSES_SCHEDULE_MINUTE", "0"))
    
    async def start(self):
        """Start the scheduler"""
        if not self.enabled:
            logger.info("Auto-apply fixed expenses is disabled via AUTO_APPLY_FIXED_EXPENSES env var")
            return
        
        if self.scheduler is not None:
            logger.warning("Scheduler already started")
            return
        
        try:
            self.scheduler = AsyncIOScheduler(timezone=APP_TIMEZONE)
            
            # Add daily job to check and apply fixed expenses
            self.scheduler.add_job(
                self.apply_due_fixed_expenses,
                trigger=CronTrigger(
                    hour=self.schedule_hour, minute=self.schedule_minute, timezone=APP_TIMEZONE
                ),
                id="daily_fixed_expenses",
                name="Apply fixed expenses daily check",
                replace_existing=True
            )
            
            self.scheduler.start()
            logger.info(f"Scheduler started. Daily job scheduled for {self.schedule_hour:02d}:{self.schedule_minute:02d} {APP_TIMEZONE}")
        except Exception as e:
            logger.error(f"Failed to start scheduler: {e}")
            raise
    
    async def shutdown(self):
        """Shutdown the scheduler"""
        if self.scheduler is not None:
            try:
                self.scheduler.shutdown(wait=True)
                logger.info("Scheduler shut down successfully")
            except Exception as e:
                logger.error(f"Error shutting down scheduler: {e}")
            finally:
                self.scheduler = None
    
    async def apply_due_fixed_expenses(self):
        """Catch up on recurring expenses. Runs on startup and once a day."""
        if not self.enabled:
            return
        try:
            created = await self.fixed_expense_service.apply_due(local_now().date())
            logger.info("Fixed expenses up to date: %d recorded", created)
        except Exception:
            logger.exception("Error applying fixed expenses")


# Global instance
scheduler_service = SchedulerService()

