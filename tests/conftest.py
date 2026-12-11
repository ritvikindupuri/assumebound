"""Shared pytest fixtures."""
import os
import sys

import boto3
import pytest
from moto import mock_aws

# boto3 builds a DynamoDB resource when src.api is imported. Without a region
# that import raises NoRegionError, and unittest.mock then reports
# "module 'src' has no attribute 'api'" because the submodule never binds.
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))

os.environ.setdefault('POWERTOOLS_LOG_LEVEL', 'ERROR')
os.environ.setdefault('POWERTOOLS_TRACE_DISABLED', 'true')
os.environ.setdefault('AWS_DEFAULT_REGION', 'us-east-1')
os.environ.setdefault('AWS_ACCESS_KEY_ID', 'testing')
os.environ.setdefault('AWS_SECRET_ACCESS_KEY', 'testing')
os.environ.setdefault('AWS_SECURITY_TOKEN', 'testing')
os.environ.setdefault('AWS_SESSION_TOKEN', 'testing')


def _table(dynamodb, name, schema, attributes, gsis=None):
    kwargs = {
        'TableName': name,
        'KeySchema': schema,
        'AttributeDefinitions': attributes,
        'BillingMode': 'PAY_PER_REQUEST',
    }
    if gsis:
        kwargs['GlobalSecondaryIndexes'] = gsis
    dynamodb.create_table(**kwargs)


@pytest.fixture
def aws(monkeypatch):
    """One mocked AWS account with the tables, keys, and role the broker uses."""
    monkeypatch.setenv('AWS_ACCESS_KEY_ID', 'testing')
    monkeypatch.setenv('AWS_SECRET_ACCESS_KEY', 'testing')
    monkeypatch.setenv('AWS_SECURITY_TOKEN', 'testing')
    monkeypatch.setenv('AWS_SESSION_TOKEN', 'testing')
    monkeypatch.setenv('AWS_DEFAULT_REGION', 'us-east-1')
    monkeypatch.setenv('AWS_REGION', 'us-east-1')
    monkeypatch.setenv('LAPTOP_SIGNING_KEY', 'test-laptop-signing-key-0123456789abcdef')
    monkeypatch.setenv('AUDIT_BUCKET', 'assumebound-audit-123456789012')
    monkeypatch.setenv('TENANTS_TABLE', 'assumebound-tenants')
    monkeypatch.setenv('SESSIONS_TABLE', 'assumebound-sessions')
    monkeypatch.setenv('AUDIT_LOG_TABLE', 'assumebound-audit-log')
    monkeypatch.setenv('APPROVALS_TABLE', 'assumebound-approvals')
    monkeypatch.setenv('LAPTOP_EXCHANGES_TABLE', 'assumebound-laptop-exchanges')

    with mock_aws():
        region = 'us-east-1'
        dynamodb = boto3.resource('dynamodb', region_name=region)
        _table(
            dynamodb,
            'assumebound-tenants',
            [{'AttributeName': 'tenant_id', 'KeyType': 'HASH'}],
            [{'AttributeName': 'tenant_id', 'AttributeType': 'S'}],
        )
        _table(
            dynamodb,
            'assumebound-sessions',
            [{'AttributeName': 'session_id', 'KeyType': 'HASH'}],
            [
                {'AttributeName': 'session_id', 'AttributeType': 'S'},
                {'AttributeName': 'tenant_id', 'AttributeType': 'S'},
                {'AttributeName': 'created_at', 'AttributeType': 'N'},
            ],
            [{
                'IndexName': 'tenant-index',
                'KeySchema': [
                    {'AttributeName': 'tenant_id', 'KeyType': 'HASH'},
                    {'AttributeName': 'created_at', 'KeyType': 'RANGE'},
                ],
                'Projection': {'ProjectionType': 'ALL'},
            }],
        )
        _table(
            dynamodb,
            'assumebound-audit-log',
            [{'AttributeName': 'log_id', 'KeyType': 'HASH'}],
            [
                {'AttributeName': 'log_id', 'AttributeType': 'S'},
                {'AttributeName': 'tenant_id', 'AttributeType': 'S'},
                {'AttributeName': 'timestamp', 'AttributeType': 'N'},
            ],
            [{
                'IndexName': 'tenant-timestamp-index',
                'KeySchema': [
                    {'AttributeName': 'tenant_id', 'KeyType': 'HASH'},
                    {'AttributeName': 'timestamp', 'KeyType': 'RANGE'},
                ],
                'Projection': {'ProjectionType': 'ALL'},
            }],
        )
        _table(
            dynamodb,
            'assumebound-approvals',
            [{'AttributeName': 'approval_id', 'KeyType': 'HASH'}],
            [{'AttributeName': 'approval_id', 'AttributeType': 'S'}],
        )
        _table(
            dynamodb,
            'assumebound-laptop-exchanges',
            [{'AttributeName': 'state_token', 'KeyType': 'HASH'}],
            [{'AttributeName': 'state_token', 'AttributeType': 'S'}],
        )

        kms = boto3.client('kms', region_name=region)
        signing_key_id = kms.create_key(
            KeyUsage='SIGN_VERIFY',
            KeySpec='RSA_2048',
            Description='audit signing',
        )['KeyMetadata']['KeyId']
        encryption_key_id = kms.create_key(Description='audit encryption')['KeyMetadata']['KeyId']
        monkeypatch.setenv('KMS_KEY_ID', signing_key_id)
        monkeypatch.setenv('S3_KMS_KEY_ID', encryption_key_id)

        s3 = boto3.client('s3', region_name=region)
        s3.create_bucket(Bucket='assumebound-audit-123456789012')
        s3.create_bucket(Bucket='test-bucket')
        s3.put_object(Bucket='test-bucket', Key='hello.txt', Body=b'hello')

        iam = boto3.client('iam', region_name=region)
        iam.create_role(
            RoleName='test-role',
            AssumeRolePolicyDocument=(
                '{"Version":"2012-10-17","Statement":[{"Effect":"Allow",'
                '"Principal":{"AWS":"*"},"Action":"sts:AssumeRole"}]}'
            ),
        )
        iam.put_role_policy(
            RoleName='test-role',
            PolicyName='s3-access',
            PolicyDocument=(
                '{"Version":"2012-10-17","Statement":[{"Effect":"Allow",'
                '"Action":"s3:*","Resource":"*"}]}'
            ),
        )

        from src import api
        api.audit_logger._last_hash_cache.clear()
        api.identity_verifier.oidc._jwks_cache.clear()
        api.identity_verifier.oidc._cache_expiry.clear()

        yield {
            'dynamodb': dynamodb,
            's3': s3,
            'kms': kms,
            'signing_key_id': signing_key_id,
            'encryption_key_id': encryption_key_id,
        }
