"""Integration tests for full AssumeBound flow."""
import pytest
import boto3
from moto import mock_aws
from datetime import datetime
from src.models import (
    Tenant, SessionPolicyRequest, PolicyAction, PolicyResource,
    CredentialMode, IdentityType
)
from src.broker import CredentialBroker
from src.audit import AuditLogger
from src.quota import QuotaManager
from src.approvals import ApprovalManager
from src.utils.config import config


@pytest.fixture
def aws_credentials(monkeypatch):
    """Mock AWS credentials."""
    monkeypatch.setenv('AWS_ACCESS_KEY_ID', 'testing')
    monkeypatch.setenv('AWS_SECRET_ACCESS_KEY', 'testing')
    monkeypatch.setenv('AWS_SECURITY_TOKEN', 'testing')
    monkeypatch.setenv('AWS_SESSION_TOKEN', 'testing')
    monkeypatch.setenv('AWS_DEFAULT_REGION', 'us-east-1')


@pytest.fixture
def dynamodb_tables(aws_credentials):
    """Create mock DynamoDB tables."""
    with mock_aws():
        dynamodb = boto3.resource('dynamodb', region_name='us-east-1')
        
        dynamodb.create_table(
            TableName='assumebound-tenants',
            KeySchema=[{'AttributeName': 'tenant_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[{'AttributeName': 'tenant_id', 'AttributeType': 'S'}],
            BillingMode='PAY_PER_REQUEST'
        )
        
        dynamodb.create_table(
            TableName='assumebound-sessions',
            KeySchema=[{'AttributeName': 'session_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[
                {'AttributeName': 'session_id', 'AttributeType': 'S'},
                {'AttributeName': 'tenant_id', 'AttributeType': 'S'},
                {'AttributeName': 'created_at', 'AttributeType': 'N'},
            ],
            BillingMode='PAY_PER_REQUEST',
            GlobalSecondaryIndexes=[
                {
                    'IndexName': 'tenant-index',
                    'KeySchema': [
                        {'AttributeName': 'tenant_id', 'KeyType': 'HASH'},
                        {'AttributeName': 'created_at', 'KeyType': 'RANGE'},
                    ],
                    'Projection': {'ProjectionType': 'ALL'}
                }
            ]
        )
        
        dynamodb.create_table(
            TableName='assumebound-audit-log',
            KeySchema=[{'AttributeName': 'log_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[
                {'AttributeName': 'log_id', 'AttributeType': 'S'},
                {'AttributeName': 'tenant_id', 'AttributeType': 'S'},
                {'AttributeName': 'timestamp', 'AttributeType': 'N'},
            ],
            BillingMode='PAY_PER_REQUEST',
            GlobalSecondaryIndexes=[
                {
                    'IndexName': 'tenant-timestamp-index',
                    'KeySchema': [
                        {'AttributeName': 'tenant_id', 'KeyType': 'HASH'},
                        {'AttributeName': 'timestamp', 'KeyType': 'RANGE'},
                    ],
                    'Projection': {'ProjectionType': 'ALL'}
                }
            ],
            StreamSpecification={
                'StreamEnabled': True,
                'StreamViewType': 'NEW_IMAGE'
            }
        )
        
        dynamodb.create_table(
            TableName='assumebound-approvals',
            KeySchema=[{'AttributeName': 'approval_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[{'AttributeName': 'approval_id', 'AttributeType': 'S'}],
            BillingMode='PAY_PER_REQUEST'
        )
        
        dynamodb.create_table(
            TableName='assumebound-quotas',
            KeySchema=[{'AttributeName': 'tenant_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[{'AttributeName': 'tenant_id', 'AttributeType': 'S'}],
            BillingMode='PAY_PER_REQUEST'
        )
        
        yield dynamodb


@pytest.fixture
def s3_bucket(aws_credentials):
    """Create mock S3 bucket."""
    with mock_aws():
        s3 = boto3.client('s3', region_name='us-east-1')
        s3.create_bucket(Bucket='assumebound-audit-123456789012')
        yield s3


@pytest.fixture
def kms_key(aws_credentials):
    """Create mock KMS key."""
    with mock_aws():
        kms = boto3.client('kms', region_name='us-east-1')
        response = kms.create_key(Description='Test key')
        key_id = response['KeyMetadata']['KeyId']
        yield key_id


@pytest.fixture
def test_tenant():
    """Create test tenant."""
    return Tenant(
        tenant_id='test-tenant',
        name='Test Tenant',
        role_arn='arn:aws:iam::123456789012:role/test-role',
        external_id='test-external-id-12345678901234567890',
        credential_mode=CredentialMode.BROKERED_CALL,
        allowed_identity_types=[IdentityType.GITHUB_ACTIONS],
        max_session_duration=3600,
        require_approval=False,
        free_tier_limit=1000,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )


@mock_aws
def test_assume_role_flow(dynamodb_tables, test_tenant):
    """Test full assume role flow."""
    broker = CredentialBroker()
    
    policy_request = SessionPolicyRequest(
        actions=[PolicyAction(service='s3', actions=['GetObject'])],
        resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::test-bucket/*'])],
        ttl=3600
    )
    
    with pytest.raises(Exception):
        session = broker.assume_role(
            test_tenant,
            policy_request,
            'github_actions:test/repo:testuser'
        )


def test_audit_log_chain(dynamodb_tables, s3_bucket, kms_key):
    """Test audit log hash chain."""
    import os
    os.environ['AUDIT_BUCKET'] = 'assumebound-audit-123456789012'
    os.environ['KMS_KEY_ID'] = kms_key
    
    logger = AuditLogger()
    
    entry1 = logger.log_event(
        tenant_id='test-tenant',
        event_type='test',
        identity_type=IdentityType.GITHUB_ACTIONS,
        source_identity='test-user',
        action='test-action',
        result='success'
    )
    
    entry2 = logger.log_event(
        tenant_id='test-tenant',
        event_type='test',
        identity_type=IdentityType.GITHUB_ACTIONS,
        source_identity='test-user',
        action='test-action',
        result='success'
    )
    
    assert entry1.previous_hash == logger.GENESIS_HASH
    assert entry2.previous_hash == entry1.entry_hash
    
    assert logger.verify_chain('test-tenant')


def test_quota_enforcement(dynamodb_tables, test_tenant):
    """Test quota enforcement."""
    manager = QuotaManager()
    
    for i in range(5):
        usage = manager.check_and_increment(test_tenant)
        assert usage.call_count == i + 1
    
    usage = manager.get_usage(test_tenant.tenant_id)
    assert usage.call_count == 5


def test_approval_flow(dynamodb_tables, test_tenant):
    """Test approval request flow."""
    manager = ApprovalManager()
    
    policy_summary = {
        'actions': [{'service': 's3', 'actions': ['GetObject']}],
        'resources': [{'resource_type': 'bucket', 'arns': ['arn:aws:s3:::bucket/*']}],
        'ttl': 3600,
    }
    
    approval = manager.request_approval(test_tenant, 'test-session', policy_summary)
    
    assert approval.status.value == 'pending'
    assert approval.approval_id is not None
    
    approved = manager.approve_request(approval.approval_id, 'admin')
    
    assert approved.status.value == 'approved'
    assert approved.responded_by == 'admin'
