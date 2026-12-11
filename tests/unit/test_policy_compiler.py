"""Tests for policy compiler."""
import pytest
from broker.policy_compiler import PolicyCompiler
from models import SessionPolicyRequest, PolicyAction, PolicyResource
from utils.exceptions import PolicyValidationError


@pytest.fixture
def compiler():
    """Create policy compiler."""
    return PolicyCompiler()


def test_compile_simple_policy(compiler):
    """Test compiling a simple policy."""
    request = SessionPolicyRequest(
        actions=[
            PolicyAction(service='s3', actions=['GetObject', 'PutObject'])
        ],
        resources=[
            PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::my-bucket/*'])
        ],
        ttl=3600
    )
    
    policy = compiler.compile_policy(request)
    
    assert policy['Version'] == '2012-10-17'
    assert len(policy['Statement']) == 1
    assert policy['Statement'][0]['Effect'] == 'Allow'
    assert 's3:GetObject' in policy['Statement'][0]['Action']
    assert 's3:PutObject' in policy['Statement'][0]['Action']
    assert 'arn:aws:s3:::my-bucket/*' in policy['Statement'][0]['Resource']


def test_compile_multiple_actions_resources(compiler):
    """Test compiling policy with multiple actions and resources."""
    request = SessionPolicyRequest(
        actions=[
            PolicyAction(service='s3', actions=['GetObject']),
            PolicyAction(service='dynamodb', actions=['Query', 'GetItem'])
        ],
        resources=[
            PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::bucket1/*']),
            PolicyResource(resource_type='table', arns=['arn:aws:dynamodb:us-east-1:123456789012:table/MyTable'])
        ],
        ttl=1800
    )
    
    policy = compiler.compile_policy(request)
    
    assert len(policy['Statement']) == 4


def test_validate_ttl_too_short(compiler):
    """Test TTL validation rejects too short TTL."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        request = SessionPolicyRequest(
            actions=[PolicyAction(service='s3', actions=['GetObject'])],
            resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::bucket/*'])],
            ttl=600
        )


def test_validate_ttl_too_long(compiler):
    """Test TTL validation rejects too long TTL."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        request = SessionPolicyRequest(
            actions=[PolicyAction(service='s3', actions=['GetObject'])],
            resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::bucket/*'])],
            ttl=50000
        )


def test_validate_service_not_allowed(compiler):
    """Test service validation rejects unauthorized services - IAM not allowed."""
    with pytest.raises(PolicyValidationError) as exc_info:
        request = SessionPolicyRequest(
            actions=[PolicyAction(service='iam', actions=['CreateUser'])],
            resources=[PolicyResource(resource_type='user', arns=['arn:aws:iam::123456789012:user/*'])],
            ttl=3600
        )
        compiler.compile_policy(request)
    
    assert "Service not allowed" in str(exc_info.value)
    assert "iam" in str(exc_info.value)


def test_validate_arn_injection(compiler):
    """Test ARN injection protection."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="potential injection"):
        request = SessionPolicyRequest(
            actions=[PolicyAction(service='s3', actions=['GetObject'])],
            resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::${injection}/*'])],
            ttl=3600
        )


def test_validate_unsafe_wildcard(compiler):
    """Test unsafe wildcard rejection - prevents arn:aws:s3:::* (all buckets)."""
    with pytest.raises(PolicyValidationError) as exc_info:
        request = SessionPolicyRequest(
            actions=[PolicyAction(service='s3', actions=['GetObject'])],
            resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::*'])],
            ttl=3600
        )
        compiler.compile_policy(request)
    
    assert "Unsafe wildcard" in str(exc_info.value)


def test_safe_wildcard_allowed(compiler):
    """Test safe wildcards are allowed."""
    request = SessionPolicyRequest(
        actions=[PolicyAction(service='s3', actions=['GetObject'])],
        resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::my-bucket/*'])],
        ttl=3600
    )
    
    policy = compiler.compile_policy(request)
    assert policy is not None


def test_default_deny_uses_assumebound_tag(compiler):
    """The default deny must match the AssumeBound session tag."""
    request = SessionPolicyRequest(
        actions=[PolicyAction(service='s3', actions=['GetObject'])],
        resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::my-bucket/*'])],
        ttl=3600,
    )
    policy = compiler.add_default_deny(compiler.compile_policy(request))
    condition = policy['Statement'][-1]['Condition']['StringNotEquals']
    assert condition['aws:PrincipalTag/AssumeBound'] == 'true'


def test_compute_policy_hash(compiler):
    """Test policy hash computation."""
    policy = {
        'Version': '2012-10-17',
        'Statement': [
            {
                'Effect': 'Allow',
                'Action': ['s3:GetObject'],
                'Resource': ['arn:aws:s3:::bucket/*']
            }
        ]
    }
    
    hash1 = compiler.compute_policy_hash(policy)
    hash2 = compiler.compute_policy_hash(policy)
    
    assert hash1 == hash2
    assert len(hash1) == 64
