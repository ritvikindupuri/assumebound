"""Hash-chained audit log with KMS-signed checkpoints."""
import boto3
from typing import Dict, Any, Optional
from datetime import datetime
import json
from models import AuditLogEntry, AuditCheckpoint, IdentityType
from utils.crypto import compute_chain_hash, generate_secure_token
from utils.config import config
from utils.time import coerce_millis, hash_timestamp, timestamp_millis


class AuditLogger:
    """Hash-chained audit logger with KMS signatures."""
    
    GENESIS_HASH = "0" * 64
    
    def __init__(self):
        self._last_hash_cache: Dict[str, str] = {}

    def _table(self):
        return boto3.resource('dynamodb').Table(config.AUDIT_LOG_TABLE)

    def _kms(self):
        return boto3.client('kms')

    def _s3(self):
        return boto3.client('s3')

    def _encryption_key(self) -> str:
        return config.S3_KMS_KEY_ID or config.KMS_KEY_ID
    
    def log_event(
        self,
        tenant_id: str,
        event_type: str,
        identity_type: IdentityType,
        source_identity: str,
        action: str,
        result: str,
        session_id: Optional[str] = None,
        resource: Optional[str] = None,
        metadata: Dict[str, Any] = None,
    ) -> AuditLogEntry:
        """Log an event with hash chain."""
        log_id = generate_secure_token(16)
        timestamp = datetime.utcnow()
        timestamp_ms = timestamp_millis(timestamp)
        
        previous_hash = self._get_last_hash(tenant_id)
        
        entry_data = {
            'log_id': log_id,
            'tenant_id': tenant_id,
            'session_id': session_id,
            'timestamp': hash_timestamp(timestamp_ms),
            'event_type': event_type,
            'identity_type': identity_type.value,
            'source_identity': source_identity,
            'action': action,
            'resource': resource,
            'result': result,
            'metadata': metadata or {},
        }
        
        entry_hash = compute_chain_hash(previous_hash, entry_data)
        
        entry = AuditLogEntry(
            log_id=log_id,
            tenant_id=tenant_id,
            session_id=session_id,
            timestamp=timestamp,
            event_type=event_type,
            identity_type=identity_type,
            source_identity=source_identity,
            action=action,
            resource=resource,
            result=result,
            previous_hash=previous_hash,
            entry_hash=entry_hash,
            metadata=metadata or {},
        )
        
        self._store_entry(entry)
        self._last_hash_cache[tenant_id] = entry_hash
        
        return entry
    
    def _get_last_hash(self, tenant_id: str) -> str:
        """Get the last hash in the chain for a tenant."""
        if tenant_id in self._last_hash_cache:
            return self._last_hash_cache[tenant_id]
        
        try:
            response = self._table().query(
                IndexName='tenant-timestamp-index',
                KeyConditionExpression='tenant_id = :tid',
                ExpressionAttributeValues={':tid': tenant_id},
                ScanIndexForward=False,
                Limit=1,
            )
            
            if response['Items']:
                last_hash = response['Items'][0]['entry_hash']
                self._last_hash_cache[tenant_id] = last_hash
                return last_hash
        except Exception:
            pass
        
        return self.GENESIS_HASH
    
    def _store_entry(self, entry: AuditLogEntry) -> None:
        """Store audit log entry in DynamoDB."""
        item = {
            'log_id': entry.log_id,
            'tenant_id': entry.tenant_id,
            'timestamp': int(entry.timestamp.timestamp() * 1000),
            'event_type': entry.event_type,
            'identity_type': entry.identity_type.value,
            'source_identity': entry.source_identity,
            'action': entry.action,
            'result': entry.result,
            'previous_hash': entry.previous_hash,
            'entry_hash': entry.entry_hash,
            'metadata': json.dumps(entry.metadata),
        }
        
        if entry.session_id:
            item['session_id'] = entry.session_id
        
        if entry.resource:
            item['resource'] = entry.resource
        
        self._table().put_item(Item=item)
    
    def verify_chain(self, tenant_id: str, start_log_id: Optional[str] = None) -> bool:
        """Verify the hash chain integrity."""
        entries = self._get_entries(tenant_id, start_log_id)
        
        if not entries:
            return True
        
        for i, entry in enumerate(entries):
            if i == 0 and not start_log_id:
                expected_previous = self.GENESIS_HASH
            elif i > 0:
                expected_previous = entries[i - 1]['entry_hash']
            else:
                continue
            
            if entry['previous_hash'] != expected_previous:
                return False
            
            entry_data = {
                'log_id': entry['log_id'],
                'tenant_id': entry['tenant_id'],
                'session_id': entry.get('session_id'),
                'timestamp': hash_timestamp(coerce_millis(entry['timestamp'])),
                'event_type': entry['event_type'],
                'identity_type': entry['identity_type'],
                'source_identity': entry['source_identity'],
                'action': entry['action'],
                'resource': entry.get('resource'),
                'result': entry['result'],
                'metadata': self._metadata(entry),
            }
            
            expected_hash = compute_chain_hash(entry['previous_hash'], entry_data)
            if entry['entry_hash'] != expected_hash:
                return False
        
        return True
    
    def _get_entries(self, tenant_id: str, start_log_id: Optional[str] = None):
        """Get audit log entries for verification."""
        entries = []
        last_key = None
        
        while True:
            kwargs = {
                'IndexName': 'tenant-timestamp-index',
                'KeyConditionExpression': 'tenant_id = :tid',
                'ExpressionAttributeValues': {':tid': tenant_id},
                'ScanIndexForward': True,
            }
            
            if last_key:
                kwargs['ExclusiveStartKey'] = last_key
            
            response = self._table().query(**kwargs)
            entries.extend(response['Items'])
            
            last_key = response.get('LastEvaluatedKey')
            if not last_key:
                break
        
        return entries

    def _metadata(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        metadata = entry.get('metadata', '{}')
        if isinstance(metadata, str):
            return json.loads(metadata) if metadata else {}
        if isinstance(metadata, dict):
            return metadata
        return {}
    
    def create_checkpoint(self, tenant_id: str, entry_count: int = 100) -> AuditCheckpoint:
        """Create a KMS-signed checkpoint."""
        entries = self._get_entries(tenant_id)
        
        if not entries:
            raise ValueError("No entries to checkpoint")
        
        recent_entries = entries[-entry_count:] if len(entries) > entry_count else entries
        
        checkpoint_id = generate_secure_token(16)
        start_entry = recent_entries[0]
        end_entry = recent_entries[-1]
        
        checkpoint_data = {
            'checkpoint_id': checkpoint_id,
            'tenant_id': tenant_id,
            'start_log_id': start_entry['log_id'],
            'end_log_id': end_entry['log_id'],
            'entry_count': len(recent_entries),
            'final_hash': end_entry['entry_hash'],
        }
        
        message = json.dumps(checkpoint_data, sort_keys=True).encode('utf-8')
        
        try:
            sign_response = self._kms().sign(
                KeyId=config.KMS_KEY_ID,
                Message=message,
                MessageType='RAW',
                SigningAlgorithm='RSASSA_PKCS1_V1_5_SHA_256',
            )
            signature = sign_response['Signature']
            if isinstance(signature, str):
                signature_hex = signature
            else:
                signature_hex = bytes(signature).hex()
        except Exception as e:
            raise RuntimeError(f"KMS signing failed: {str(e)}")

        start_ms = coerce_millis(start_entry['timestamp'])
        end_ms = coerce_millis(end_entry['timestamp'])
        
        checkpoint = AuditCheckpoint(
            checkpoint_id=checkpoint_id,
            tenant_id=tenant_id,
            start_log_id=start_entry['log_id'],
            end_log_id=end_entry['log_id'],
            start_timestamp=datetime.utcfromtimestamp(start_ms / 1000),
            end_timestamp=datetime.utcfromtimestamp(end_ms / 1000),
            entry_count=len(recent_entries),
            final_hash=end_entry['entry_hash'],
            kms_signature=signature_hex,
            created_at=datetime.utcnow(),
        )
        
        self._store_checkpoint(checkpoint)
        
        return checkpoint
    
    def _store_checkpoint(self, checkpoint: AuditCheckpoint) -> None:
        """Store checkpoint in S3."""
        key = f"checkpoints/{checkpoint.tenant_id}/{checkpoint.checkpoint_id}.json"
        data = checkpoint.model_dump_json(indent=2)
        
        self._s3().put_object(
            Bucket=config.AUDIT_BUCKET,
            Key=key,
            Body=data.encode('utf-8'),
            ServerSideEncryption='aws:kms',
            SSEKMSKeyId=self._encryption_key(),
        )
    
    def export_audit_log(self, tenant_id: str, start_date: datetime, 
                        end_date: datetime) -> str:
        """Export audit log to S3."""
        entries = self._get_entries_in_range(tenant_id, start_date, end_date)
        
        export_id = generate_secure_token(16)
        key = f"exports/{tenant_id}/{export_id}.json"
        
        export_data = {
            'tenant_id': tenant_id,
            'export_id': export_id,
            'start_date': start_date.isoformat(),
            'end_date': end_date.isoformat(),
            'entry_count': len(entries),
            'entries': entries,
        }
        
        self._s3().put_object(
            Bucket=config.AUDIT_BUCKET,
            Key=key,
            Body=json.dumps(export_data, indent=2, default=str).encode('utf-8'),
            ServerSideEncryption='aws:kms',
            SSEKMSKeyId=self._encryption_key(),
        )
        
        return f"s3://{config.AUDIT_BUCKET}/{key}"
    
    def _get_entries_in_range(self, tenant_id: str, start_date: datetime, 
                             end_date: datetime):
        """Get entries within date range."""
        entries = []
        last_key = None
        
        start_ts = int(start_date.timestamp() * 1000)
        end_ts = int(end_date.timestamp() * 1000)
        
        while True:
            kwargs = {
                'IndexName': 'tenant-timestamp-index',
                'KeyConditionExpression': 'tenant_id = :tid AND #ts BETWEEN :start AND :end',
                'ExpressionAttributeNames': {'#ts': 'timestamp'},
                'ExpressionAttributeValues': {
                    ':tid': tenant_id,
                    ':start': start_ts,
                    ':end': end_ts,
                },
                'ScanIndexForward': True,
            }
            
            if last_key:
                kwargs['ExclusiveStartKey'] = last_key
            
            response = self._table().query(**kwargs)
            entries.extend(response['Items'])
            
            last_key = response.get('LastEvaluatedKey')
            if not last_key:
                break
        
        return entries
