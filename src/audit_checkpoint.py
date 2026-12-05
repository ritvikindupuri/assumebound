"""Audit checkpoint handler for DynamoDB Streams."""
import json
from typing import Dict, Any
from aws_lambda_powertools import Logger
from audit import AuditLogger

logger = Logger()
audit_logger = AuditLogger()

CHECKPOINT_BATCH_SIZE = 100
checkpoint_counters: Dict[str, int] = {}


def handler(event: dict, context: Any) -> dict:
    """Process DynamoDB stream events and create checkpoints."""
    try:
        for record in event.get('Records', []):
            if record['eventName'] == 'INSERT':
                process_insert(record)
        
        create_checkpoints_if_needed()
        
        return {'statusCode': 200, 'body': 'Processed'}
    
    except Exception as e:
        logger.exception("Checkpoint handler error")
        return {'statusCode': 500, 'body': str(e)}


def process_insert(record: dict) -> None:
    """Process an INSERT record."""
    try:
        new_image = record['dynamodb'].get('NewImage', {})
        tenant_id = new_image.get('tenant_id', {}).get('S')
        
        if not tenant_id:
            return
        
        if tenant_id not in checkpoint_counters:
            checkpoint_counters[tenant_id] = 0
        
        checkpoint_counters[tenant_id] += 1
    
    except Exception as e:
        logger.warning(f"Failed to process insert: {e}")


def create_checkpoints_if_needed() -> None:
    """Create checkpoints for tenants with enough entries."""
    for tenant_id, count in checkpoint_counters.items():
        if count >= CHECKPOINT_BATCH_SIZE:
            try:
                checkpoint = audit_logger.create_checkpoint(tenant_id, CHECKPOINT_BATCH_SIZE)
                logger.info(f"Created checkpoint for tenant {tenant_id}: {checkpoint.checkpoint_id}")
                checkpoint_counters[tenant_id] = 0
            except Exception as e:
                logger.warning(f"Failed to create checkpoint for {tenant_id}: {e}")
