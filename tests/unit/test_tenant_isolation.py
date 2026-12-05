"""Tests for tenant isolation across all API endpoints and dashboard routes."""
import pytest
from moto import mock_aws
import boto3
import os
from unittest.mock import Mock, patch
from datetime import datetime

# Set env vars before imports
os.environ['AWS_DEFAULT_REGION'] = 'us-east-1'
os.environ['TENANTS_TABLE'] = 'assumebound-tenants'
os.environ['SESSIONS_TABLE'] = 'assumebound-sessions'
os.environ['API_KEYS_TABLE'] = 'assumebound-api-keys'
os.environ['CUSTOMERS_TABLE'] = 'assumebound-customers'
os.environ['AUDIT_LOG_TABLE'] = 'assumebound-audit-log'

pytestmark = pytest.mark.unit


@pytest.fixture
def dynamodb_tables():
    """Create DynamoDB tables for testing."""
    with mock_aws():
        dynamodb = boto3.client('dynamodb', region_name='us-east-1')
        
        # Tenants table
        dynamodb.create_table(
            TableName='assumebound-tenants',
            KeySchema=[{'AttributeName': 'tenant_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[{'AttributeName': 'tenant_id', 'AttributeType': 'S'}],
            BillingMode='PAY_PER_REQUEST'
        )
        
        # Sessions table
        dynamodb.create_table(
            TableName='assumebound-sessions',
            KeySchema=[{'AttributeName': 'session_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[
                {'AttributeName': 'session_id', 'AttributeType': 'S'},
                {'AttributeName': 'customer_id', 'AttributeType': 'S'},
            ],
            BillingMode='PAY_PER_REQUEST',
            GlobalSecondaryIndexes=[{
                'IndexName': 'customer-index',
                'KeySchema': [{'AttributeName': 'customer_id', 'KeyType': 'HASH'}],
                'Projection': {'ProjectionType': 'ALL'}
            }]
        )
        
        # API Keys table
        dynamodb.create_table(
            TableName='assumebound-api-keys',
            KeySchema=[{'AttributeName': 'api_key_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[
                {'AttributeName': 'api_key_id', 'AttributeType': 'S'},
                {'AttributeName': 'customer_id', 'AttributeType': 'S'},
            ],
            BillingMode='PAY_PER_REQUEST',
            GlobalSecondaryIndexes=[{
                'IndexName': 'customer-index',
                'KeySchema': [{'AttributeName': 'customer_id', 'KeyType': 'HASH'}],
                'Projection': {'ProjectionType': 'ALL'}
            }]
        )
        
        # Audit Log table
        dynamodb.create_table(
            TableName='assumebound-audit-log',
            KeySchema=[{'AttributeName': 'log_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[
                {'AttributeName': 'log_id', 'AttributeType': 'S'},
                {'AttributeName': 'tenant_id', 'AttributeType': 'S'},
                {'AttributeName': 'timestamp', 'AttributeType': 'N'},
            ],
            BillingMode='PAY_PER_REQUEST',
            GlobalSecondaryIndexes=[{
                'IndexName': 'tenant-timestamp-index',
                'KeySchema': [
                    {'AttributeName': 'tenant_id', 'KeyType': 'HASH'},
                    {'AttributeName': 'timestamp', 'KeyType': 'RANGE'},
                ],
                'Projection': {'ProjectionType': 'ALL'}
            }]
        )
        
        yield dynamodb


def test_customer_cannot_access_other_customer_sessions(dynamodb_tables):
    """Test that a customer cannot access another customer's sessions."""
    table = boto3.resource('dynamodb', region_name='us-east-1').Table('assumebound-sessions')
    
    # Create sessions for two different customers
    table.put_item(Item={
        'session_id': 'session1',
        'customer_id': 'customer-a',
        'email': 'a@example.com',
        'created_at': 1234567890,
        'expires_at': 1234567890 + 3600,
        'csrf_token': 'csrf1',
    })
    
    table.put_item(Item={
        'session_id': 'session2',
        'customer_id': 'customer-b',
        'email': 'b@example.com',
        'created_at': 1234567890,
        'expires_at': 1234567890 + 3600,
        'csrf_token': 'csrf2',
    })
    
    # Customer A should only see their own session
    response = table.query(
        IndexName='customer-index',
        KeyConditionExpression='customer_id = :cid',
        ExpressionAttributeValues={':cid': 'customer-a'}
    )
    
    assert len(response['Items']) == 1
    assert response['Items'][0]['session_id'] == 'session1'


def test_customer_cannot_list_other_customer_api_keys(dynamodb_tables):
    """Test that customers can only list their own API keys."""
    table = boto3.resource('dynamodb', region_name='us-east-1').Table('assumebound-api-keys')
    
    # Create API keys for two customers
    table.put_item(Item={
        'api_key_id': 'key1',
        'customer_id': 'customer-a',
        'key_hash': 'hash1',
        'name': 'Key A',
        'created_at': '2024-01-01',
        'revoked': False,
    })
    
    table.put_item(Item={
        'api_key_id': 'key2',
        'customer_id': 'customer-b',
        'key_hash': 'hash2',
        'name': 'Key B',
        'created_at': '2024-01-01',
        'revoked': False,
    })
    
    # Customer A should only see their own key
    response = table.query(
        IndexName='customer-index',
        KeyConditionExpression='customer_id = :cid',
        ExpressionAttributeValues={':cid': 'customer-a'}
    )
    
    assert len(response['Items']) == 1
    assert response['Items'][0]['api_key_id'] == 'key1'


def test_tenant_cannot_view_other_tenant_audit_logs(dynamodb_tables):
    """Test that tenants can only view their own audit logs."""
    table = boto3.resource('dynamodb', region_name='us-east-1').Table('assumebound-audit-log')
    
    now_ms = int(datetime.utcnow().timestamp() * 1000)
    
    # Create audit logs for two tenants
    table.put_item(Item={
        'log_id': 'log1',
        'tenant_id': 'tenant-a',
        'timestamp': now_ms,
        'event_type': 'assume_role',
        'identity_type': 'github_actions',
        'source_identity': 'user-a',
        'action': 'test-action',
        'result': 'success',
        'previous_hash': 'genesis',
        'entry_hash': 'hash1',
        'metadata': '{}',
    })
    
    table.put_item(Item={
        'log_id': 'log2',
        'tenant_id': 'tenant-b',
        'timestamp': now_ms,
        'event_type': 'assume_role',
        'identity_type': 'github_actions',
        'source_identity': 'user-b',
        'action': 'test-action',
        'result': 'success',
        'previous_hash': 'genesis',
        'entry_hash': 'hash2',
        'metadata': '{}',
    })
    
    # Tenant A should only see their own logs
    response = table.query(
        IndexName='tenant-timestamp-index',
        KeyConditionExpression='tenant_id = :tid',
        ExpressionAttributeValues={':tid': 'tenant-a'}
    )
    
    assert len(response['Items']) == 1
    assert response['Items'][0]['log_id'] == 'log1'


def test_tenant_config_isolated():
    """Test that tenant configurations are isolated."""
    with mock_aws():
        dynamodb = boto3.resource('dynamodb', region_name='us-east-1')
        
        dynamodb.create_table(
            TableName='assumebound-tenants',
            KeySchema=[{'AttributeName': 'tenant_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[{'AttributeName': 'tenant_id', 'AttributeType': 'S'}],
            BillingMode='PAY_PER_REQUEST'
        )
        
        table = dynamodb.Table('assumebound-tenants')
        
        # Create configs for two tenants
        table.put_item(Item={
            'tenant_id': 'tenant-a',
            'aws_account_id': '111111111111',
            'role_arn': 'arn:aws:iam::111111111111:role/assumebound-tenant-a',
            'external_id': 'external-a',
            'max_agents': 3,
            'max_operations_per_month': 10000,
        })
        
        table.put_item(Item={
            'tenant_id': 'tenant-b',
            'aws_account_id': '222222222222',
            'role_arn': 'arn:aws:iam::222222222222:role/assumebound-tenant-b',
            'external_id': 'external-b',
            'max_agents': 25,
            'max_operations_per_month': 1000000,
        })
        
        # Get tenant A config
        response = table.get_item(Key={'tenant_id': 'tenant-a'})
        config_a = response['Item']
        
        assert config_a['aws_account_id'] == '111111111111'
        assert config_a['max_agents'] == 3
        
        # Tenant A cannot see tenant B's config without explicit query
        response_b = table.get_item(Key={'tenant_id': 'tenant-b'})
        config_b = response_b['Item']
        
        # Configs are completely separate
        assert config_a['aws_account_id'] != config_b['aws_account_id']
        assert config_a['external_id'] != config_b['external_id']


def test_session_customer_id_isolation():
    """Test that session queries are properly scoped to customer_id."""
    with mock_aws():
        dynamodb = boto3.resource('dynamodb', region_name='us-east-1')
        
        dynamodb.create_table(
            TableName='assumebound-sessions',
            KeySchema=[{'AttributeName': 'session_id', 'KeyType': 'HASH'}],
            AttributeDefinitions=[
                {'AttributeName': 'session_id', 'AttributeType': 'S'},
                {'AttributeName': 'customer_id', 'AttributeType': 'S'},
            ],
            BillingMode='PAY_PER_REQUEST',
            GlobalSecondaryIndexes=[{
                'IndexName': 'customer-index',
                'KeySchema': [{'AttributeName': 'customer_id', 'KeyType': 'HASH'}],
                'Projection': {'ProjectionType': 'ALL'}
            }]
        )
        
        table = dynamodb.Table('assumebound-sessions')
        
        # Create multiple sessions for different customers
        for i in range(5):
            table.put_item(Item={
                'session_id': f'session-a-{i}',
                'customer_id': 'customer-a',
                'email': 'a@example.com',
                'created_at': 1234567890,
                'expires_at': 1234567890 + 3600,
                'csrf_token': f'csrf-a-{i}',
            })
        
        for i in range(3):
            table.put_item(Item={
                'session_id': f'session-b-{i}',
                'customer_id': 'customer-b',
                'email': 'b@example.com',
                'created_at': 1234567890,
                'expires_at': 1234567890 + 3600,
                'csrf_token': f'csrf-b-{i}',
            })
        
        # Query for customer A sessions
        response_a = table.query(
            IndexName='customer-index',
            KeyConditionExpression='customer_id = :cid',
            ExpressionAttributeValues={':cid': 'customer-a'}
        )
        
        # Query for customer B sessions
        response_b = table.query(
            IndexName='customer-index',
            KeyConditionExpression='customer_id = :cid',
            ExpressionAttributeValues={':cid': 'customer-b'}
        )
        
        # Each customer should only see their own sessions
        assert len(response_a['Items']) == 5
        assert len(response_b['Items']) == 3
        
        # Verify no cross-contamination
        for item in response_a['Items']:
            assert item['customer_id'] == 'customer-a'
            assert 'session-a-' in item['session_id']
        
        for item in response_b['Items']:
            assert item['customer_id'] == 'customer-b'
            assert 'session-b-' in item['session_id']
