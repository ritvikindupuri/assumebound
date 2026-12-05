"""Quota management for free-tier limits."""
import boto3
from typing import Optional
from datetime import datetime
from models import QuotaUsage, Tenant
from utils.config import config
from utils.exceptions import QuotaExceededError


class QuotaManager:
    """Manage per-tenant usage quotas."""
    
    def __init__(self):
        self.dynamodb = boto3.resource('dynamodb')
        self.table = self.dynamodb.Table(config.QUOTAS_TABLE)
    
    def check_and_increment(self, tenant: Tenant) -> QuotaUsage:
        """Check quota and increment usage."""
        period = self._get_current_period()
        
        try:
            response = self.table.get_item(
                Key={'tenant_id': tenant.tenant_id}
            )
            
            if 'Item' in response:
                usage = self._parse_usage(response['Item'])
                
                if usage.period != period:
                    usage = self._reset_quota(tenant, period)
                
                if usage.call_count >= usage.limit:
                    raise QuotaExceededError(
                        f"Quota exceeded for tenant {tenant.tenant_id}: "
                        f"{usage.call_count}/{usage.limit}"
                    )
                
                self._increment_usage(tenant.tenant_id)
                usage.call_count += 1
            else:
                usage = self._initialize_quota(tenant, period)
        
        except QuotaExceededError:
            raise
        except Exception as e:
            raise QuotaExceededError(f"Quota check failed: {str(e)}")
        
        return usage
    
    def get_usage(self, tenant_id: str) -> Optional[QuotaUsage]:
        """Get current usage for a tenant."""
        try:
            response = self.table.get_item(Key={'tenant_id': tenant_id})
            
            if 'Item' not in response:
                return None
            
            return self._parse_usage(response['Item'])
        except Exception:
            return None
    
    def _initialize_quota(self, tenant: Tenant, period: str) -> QuotaUsage:
        """Initialize quota for new period."""
        now = datetime.utcnow()
        
        usage = QuotaUsage(
            tenant_id=tenant.tenant_id,
            period=period,
            call_count=1,
            last_reset=now,
            limit=tenant.free_tier_limit,
        )
        
        item = {
            'tenant_id': usage.tenant_id,
            'period': usage.period,
            'call_count': usage.call_count,
            'last_reset': usage.last_reset.isoformat(),
            'limit': usage.limit,
        }
        
        self.table.put_item(Item=item)
        
        return usage
    
    def _reset_quota(self, tenant: Tenant, period: str) -> QuotaUsage:
        """Reset quota for new period."""
        now = datetime.utcnow()
        
        usage = QuotaUsage(
            tenant_id=tenant.tenant_id,
            period=period,
            call_count=1,
            last_reset=now,
            limit=tenant.free_tier_limit,
        )
        
        self.table.update_item(
            Key={'tenant_id': tenant.tenant_id},
            UpdateExpression='SET period = :period, call_count = :count, last_reset = :reset',
            ExpressionAttributeValues={
                ':period': period,
                ':count': 1,
                ':reset': now.isoformat(),
            },
        )
        
        return usage
    
    def _increment_usage(self, tenant_id: str) -> None:
        """Increment usage count."""
        self.table.update_item(
            Key={'tenant_id': tenant_id},
            UpdateExpression='SET call_count = call_count + :inc',
            ExpressionAttributeValues={':inc': 1},
        )
    
    def _parse_usage(self, item: dict) -> QuotaUsage:
        """Parse DynamoDB item into QuotaUsage."""
        return QuotaUsage(
            tenant_id=item['tenant_id'],
            period=item['period'],
            call_count=item['call_count'],
            last_reset=datetime.fromisoformat(item['last_reset']),
            limit=item['limit'],
        )
    
    def _get_current_period(self) -> str:
        """Get current quota period (YYYY-MM)."""
        now = datetime.utcnow()
        return now.strftime('%Y-%m')
