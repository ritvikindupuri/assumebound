"""Tests for cryptographic utilities."""
import pytest
from src.utils.crypto import (
    compute_hash,
    compute_chain_hash,
    generate_secure_token,
    verify_hash,
    sanitize_arn,
    validate_action,
)


def test_compute_hash():
    """Test hash computation."""
    data = {'key': 'value', 'number': 42}
    hash1 = compute_hash(data)
    hash2 = compute_hash(data)
    
    assert hash1 == hash2
    assert len(hash1) == 64
    
    different_data = {'key': 'different'}
    hash3 = compute_hash(different_data)
    assert hash3 != hash1


def test_compute_chain_hash():
    """Test hash chain computation."""
    prev_hash = "0" * 64
    data = {'key': 'value'}
    
    chain_hash = compute_chain_hash(prev_hash, data)
    
    assert len(chain_hash) == 64
    assert chain_hash != prev_hash


def test_generate_secure_token():
    """Test secure token generation."""
    token1 = generate_secure_token(32)
    token2 = generate_secure_token(32)
    
    assert token1 != token2
    assert len(token1) > 0


def test_verify_hash():
    """Test hash verification."""
    data = {'key': 'value'}
    expected_hash = compute_hash(data)
    
    assert verify_hash(data, expected_hash)
    assert not verify_hash(data, "wrong_hash")


def test_sanitize_arn_valid():
    """Test ARN sanitization with valid ARNs."""
    arn = "arn:aws:s3:::my-bucket/*"
    assert sanitize_arn(arn) == arn


def test_sanitize_arn_injection():
    """Test ARN sanitization rejects injection attempts."""
    with pytest.raises(ValueError, match="potential injection"):
        sanitize_arn("arn:aws:s3:::${injection}")
    
    with pytest.raises(ValueError, match="potential injection"):
        sanitize_arn("arn:aws:s3:::#{injection}")


def test_sanitize_arn_invalid_format():
    """Test ARN sanitization rejects invalid format."""
    with pytest.raises(ValueError, match="Invalid ARN format"):
        sanitize_arn("not-an-arn")


def test_validate_action_valid():
    """Test action validation with valid actions."""
    assert validate_action("s3:GetObject")
    assert validate_action("s3:*")
    assert validate_action("dynamodb:PutItem")


def test_validate_action_invalid():
    """Test action validation rejects invalid actions."""
    assert not validate_action("")
    assert not validate_action("s3:*GetObject")
    assert not validate_action("invalid")
    assert not validate_action("s3")
