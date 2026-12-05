"""Cryptographic utilities."""
import hashlib
import hmac
import secrets
from typing import Dict, Any
import json


def compute_hash(data: Dict[str, Any]) -> str:
    """Compute SHA-256 hash of data."""
    canonical = json.dumps(data, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def compute_chain_hash(previous_hash: str, current_data: Dict[str, Any]) -> str:
    """Compute hash chain value."""
    current_hash = compute_hash(current_data)
    combined = f"{previous_hash}{current_hash}"
    return hashlib.sha256(combined.encode('utf-8')).hexdigest()


def generate_secure_token(length: int = 32) -> str:
    """Generate a cryptographically secure random token."""
    return secrets.token_urlsafe(length)


def verify_hash(data: Dict[str, Any], expected_hash: str) -> bool:
    """Verify data matches expected hash."""
    actual_hash = compute_hash(data)
    return hmac.compare_digest(actual_hash, expected_hash)


def sanitize_arn(arn: str) -> str:
    """Sanitize ARN to prevent injection attacks."""
    if '${' in arn or '#{' in arn:
        raise ValueError(f"ARN contains potential injection: {arn}")
    if not arn.startswith('arn:aws:'):
        raise ValueError(f"Invalid ARN format: {arn}")
    return arn


def validate_action(action: str) -> bool:
    """Validate IAM action format."""
    if not action:
        return False
    if '*' in action and not action.endswith('*'):
        return False
    parts = action.split(':')
    if len(parts) != 2:
        return False
    return True
