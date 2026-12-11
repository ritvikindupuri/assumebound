"""Audit checkpoint handler for DynamoDB Streams."""
from typing import Any, Dict

from aws_lambda_powertools import Logger

from audit import AuditLogger

logger = Logger()
audit_logger = AuditLogger()

CHECKPOINT_BATCH_SIZE = 100


def handler(event: dict, context: Any) -> dict:
    """Sign a checkpoint when a tenant's log crosses a batch boundary."""
    try:
        added = _count_inserts(event)
        for tenant_id, inserted in added.items():
            _checkpoint_if_boundary(tenant_id, inserted)
        return {'statusCode': 200, 'body': 'Processed'}
    except Exception:
        logger.exception("Checkpoint handler error")
        return {'statusCode': 500, 'body': 'Checkpoint handler error'}


def _count_inserts(event: dict) -> Dict[str, int]:
    added: Dict[str, int] = {}
    for record in event.get('Records', []):
        if record.get('eventName') != 'INSERT':
            continue
        new_image = record.get('dynamodb', {}).get('NewImage', {})
        tenant_id = new_image.get('tenant_id', {}).get('S')
        if tenant_id:
            added[tenant_id] = added.get(tenant_id, 0) + 1
    return added


def _checkpoint_if_boundary(tenant_id: str, inserted: int) -> None:
    """Checkpoint from the durable log count, not an in-memory counter."""
    total = len(audit_logger._get_entries(tenant_id))
    previous = max(total - inserted, 0)
    if total // CHECKPOINT_BATCH_SIZE <= previous // CHECKPOINT_BATCH_SIZE:
        return
    checkpoint = audit_logger.create_checkpoint(tenant_id, CHECKPOINT_BATCH_SIZE)
    logger.info("Created checkpoint for tenant %s: %s", tenant_id, checkpoint.checkpoint_id)
