"""Offline audit log verifier."""
import json
from typing import Any, Dict
from utils.crypto import compute_chain_hash
from utils.time import coerce_millis, hash_timestamp


class AuditLogVerifier:
    """Verify audit log integrity offline."""
    
    GENESIS_HASH = "0" * 64
    
    def verify_export(self, export_data: Dict[str, Any]) -> Dict[str, Any]:
        """Verify an exported audit log."""
        entries = export_data.get('entries', [])
        
        if not entries:
            return {
                'valid': True,
                'entry_count': 0,
                'errors': [],
            }
        
        errors = []
        
        for i, entry in enumerate(entries):
            if i == 0:
                expected_previous = self.GENESIS_HASH if entry.get('previous_hash') == self.GENESIS_HASH else None
            else:
                expected_previous = entries[i - 1]['entry_hash']
            
            if expected_previous and entry['previous_hash'] != expected_previous:
                errors.append({
                    'entry_index': i,
                    'log_id': entry.get('log_id'),
                    'error': 'Chain break',
                    'expected_previous': expected_previous,
                    'actual_previous': entry['previous_hash'],
                })
                continue
            
            if not self._verify_entry_hash(entry):
                errors.append({
                    'entry_index': i,
                    'log_id': entry.get('log_id'),
                    'error': 'Hash mismatch',
                })
        
        return {
            'valid': len(errors) == 0,
            'entry_count': len(entries),
            'errors': errors,
        }
    
    def _verify_entry_hash(self, entry: Dict[str, Any]) -> bool:
        """Verify individual entry hash."""
        try:
            entry_data = self._entry_data(entry)
            expected_hash = compute_chain_hash(entry['previous_hash'], entry_data)
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        return entry['entry_hash'] == expected_hash

    def _entry_data(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        metadata = entry.get('metadata', '{}')
        if isinstance(metadata, str):
            metadata = json.loads(metadata) if metadata else {}
        elif metadata is None:
            metadata = {}
        return {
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
            'metadata': metadata,
        }
    
    def verify_checkpoint(self, checkpoint: Dict[str, Any], 
                         public_key: bytes) -> bool:
        """Verify KMS checkpoint signature (requires public key)."""
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.backends import default_backend
        
        checkpoint_data = {
            'checkpoint_id': checkpoint['checkpoint_id'],
            'tenant_id': checkpoint['tenant_id'],
            'start_log_id': checkpoint['start_log_id'],
            'end_log_id': checkpoint['end_log_id'],
            'entry_count': checkpoint['entry_count'],
            'final_hash': checkpoint['final_hash'],
        }
        
        message = json.dumps(checkpoint_data, sort_keys=True).encode('utf-8')
        signature = bytes.fromhex(checkpoint['kms_signature'])
        
        try:
            public_key_obj = serialization.load_pem_public_key(
                public_key,
                backend=default_backend()
            )
            
            public_key_obj.verify(
                signature,
                message,
                padding.PKCS1v15(),
                hashes.SHA256()
            )
            return True
        except Exception:
            return False
