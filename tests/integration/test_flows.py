"""End-to-end API flows: issuance, brokered calls, approvals, identities, and audit."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlencode

import boto3
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from src.api import handler
from src.audit.verifier import AuditLogVerifier

GITHUB_ISSUER = 'https://token.actions.githubusercontent.com'
K8S_ISSUER = 'https://k8s.example.com'
ROLE_ARN = 'arn:aws:iam::123456789012:role/test-role'


def _rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


PRIVATE_KEY = _rsa_key()
KID = 'test-key'


def _public_jwk():
    jwk = json.loads(RSAAlgorithm.to_jwk(PRIVATE_KEY.public_key()))
    jwk.update({'kid': KID, 'alg': 'RS256', 'use': 'sig'})
    return jwk


def _sign(claims):
    token = jwt.encode(claims, PRIVATE_KEY, algorithm='RS256', headers={'kid': KID})
    return token.decode('utf-8') if isinstance(token, bytes) else token


def _github_claims():
    now = datetime.now(timezone.utc)
    return {
        'iss': GITHUB_ISSUER,
        'sub': 'repo:org/repo:ref:refs/heads/main',
        'aud': 'sts.amazonaws.com',
        'repository': 'org/repo',
        'actor': 'octocat',
        'workflow': 'ci',
        'ref': 'refs/heads/main',
        'sha': 'abc',
        'run_id': '1',
        'iat': int(now.timestamp()),
        'exp': int((now + timedelta(minutes=10)).timestamp()),
    }


def _k8s_claims():
    now = datetime.now(timezone.utc)
    return {
        'iss': K8S_ISSUER,
        'sub': 'system:serviceaccount:default:builder',
        'kubernetes.io': {
            'namespace': 'default',
            'serviceaccount': {'name': 'builder', 'uid': 'abc'},
        },
        'iat': int(now.timestamp()),
        'exp': int((now + timedelta(minutes=10)).timestamp()),
    }


def _routes_for(issuer, jwks_path):
    jwks_uri = f'{issuer}{jwks_path}'
    return {
        f'{issuer}/.well-known/openid-configuration': {'jwks_uri': jwks_uri},
        jwks_uri: {'keys': [_public_jwk()]},
    }


def install_oidc(monkeypatch, routes):
    def fake_get(url, timeout=None, allow_redirects=None, **kwargs):
        if url not in routes:
            raise AssertionError(f'unexpected GET {url}')
        response = Mock()
        response.status_code = 200
        response.json.return_value = routes[url]
        response.raise_for_status.return_value = None
        return response

    monkeypatch.setattr('src.auth.oidc.requests.get', fake_get)


def install_github_user(monkeypatch, login='secadmin'):
    def fake_get(url, headers=None, timeout=None, **kwargs):
        response = Mock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {'login': login, 'id': 42, 'email': f'{login}@example.com'}
        return response

    monkeypatch.setattr('src.auth.laptop.requests.get', fake_get)


def put_tenant(aws, **overrides):
    now = datetime.utcnow().isoformat()
    item = {
        'tenant_id': 'tenant-a',
        'name': 'Tenant A',
        'role_arn': ROLE_ARN,
        'external_id': 'external-id-1234567890',
        'credential_mode': 'brokered_call',
        'allowed_identity_types': [
            'github_actions',
            'kubernetes',
            'sandbox_jwt',
            'laptop_agent',
        ],
        'max_session_duration': 3600,
        'require_approval': False,
        'free_tier_limit': 1000,
        'created_at': now,
        'updated_at': now,
        'metadata': json.dumps({'max_agents': 10}),
        'approvers': ['laptop_agent:secadmin'],
        'oidc_issuers': [K8S_ISSUER],
    }
    item.update(overrides)
    aws['dynamodb'].Table('assumebound-tenants').put_item(Item=item)
    return item


def policy_request(actions=None, ttl=3600):
    return {
        'actions': [{'service': 's3', 'actions': actions or ['GetObject']}],
        'resources': [{
            'resource_type': 'bucket',
            'arns': ['arn:aws:s3:::test-bucket/*'],
        }],
        'ttl': ttl,
    }


def invoke(method, path, body=None, query=None):
    query = query or None
    event = {
        'version': '2.0',
        'routeKey': '$default',
        'rawPath': path,
        'rawQueryString': urlencode(query) if query else '',
        'headers': {'content-type': 'application/json'},
        'queryStringParameters': query,
        'requestContext': {
            'accountId': '123456789012',
            'apiId': 'test',
            'domainName': 'test.local',
            'domainPrefix': 'test',
            'http': {
                'method': method,
                'path': path,
                'protocol': 'HTTP/1.1',
                'sourceIp': '127.0.0.1',
                'userAgent': 'pytest',
            },
            'requestId': 'req-1',
            'routeKey': '$default',
            'stage': '$default',
            'time': '11/Dec/2026:00:00:00 +0000',
            'timeEpoch': 1765411200000,
        },
        'body': json.dumps(body) if body is not None else None,
        'isBase64Encoded': False,
    }
    context = SimpleNamespace(
        function_name='assumebound',
        memory_limit_in_mb=512,
        invoked_function_arn='arn:aws:lambda:us-east-1:123456789012:function:assumebound',
        aws_request_id='req-1',
        get_remaining_time_in_millis=lambda: 30000,
    )
    result = handler(event, context)
    raw = result.get('body')
    parsed = json.loads(raw) if isinstance(raw, str) and raw else raw
    return result['statusCode'], parsed


def issue(monkeypatch, aws, identity_token, identity_type='github_actions', **extra):
    install_oidc(monkeypatch, _routes_for(GITHUB_ISSUER, '/.well-known/jwks'))
    body = {
        'tenant_id': 'tenant-a',
        'identity_token': identity_token,
        'identity_type': identity_type,
        'policy_request': policy_request(ttl=extra.pop('ttl', 3600)),
    }
    body.update(extra)
    return invoke('POST', '/v1/credentials', body)


def test_github_actions_mints_credentials(aws, monkeypatch):
    put_tenant(aws, credential_mode='mint_credentials')
    status, body = issue(monkeypatch, aws, _sign(_github_claims()))
    assert status == 200, body
    assert body['credential_mode'] == 'mint_credentials'
    assert body['credentials']['AccessKeyId']
    assert body['credentials']['SessionToken']

    legacy, legacy_body = invoke('POST', '/assume-role', {
        'tenant_id': 'tenant-a',
        'identity_token': _sign(_github_claims()),
        'identity_type': 'github_actions',
        'policy_request': policy_request(),
    })
    assert legacy == 200, legacy_body
    assert legacy_body['credentials']['SecretAccessKey']


def test_brokered_call_hides_keys_and_runs_the_api(aws, monkeypatch):
    put_tenant(aws, credential_mode='brokered_call')
    status, body = issue(monkeypatch, aws, _sign(_github_claims()))
    assert status == 200, body
    assert body['credential_mode'] == 'brokered_call'
    assert 'credentials' not in body
    assert 'SecretAccessKey' not in json.dumps(body)

    stored = aws['dynamodb'].Table('assumebound-sessions').get_item(
        Key={'session_id': body['session_id']}
    )['Item']
    assert 'SecretAccessKey' in stored['credentials']

    called, result = invoke('POST', '/v1/actions', {
        'session_id': body['session_id'],
        'service': 's3',
        'action': 'GetObject',
        'parameters': {'Bucket': 'test-bucket', 'Key': 'hello.txt'},
    })
    assert called == 200, result
    assert result['result']['Body'] == 'hello'

    legacy, legacy_result = invoke('POST', '/brokered-call', {
        'session_id': body['session_id'],
        'service': 's3',
        'action': 'put_object',
        'parameters': {'Bucket': 'test-bucket', 'Key': 'other.txt', 'Body': 'nope'},
    })
    assert legacy == 403, legacy_result

    denied, denied_body = invoke('POST', '/v1/actions', {
        'session_id': body['session_id'],
        'service': 's3',
        'action': 'DeleteObject',
        'parameters': {'Bucket': 'test-bucket', 'Key': 'hello.txt'},
    })
    assert denied == 403, denied_body


def test_kubernetes_issuer_is_reachable_when_registered(aws, monkeypatch):
    put_tenant(aws, credential_mode='mint_credentials')
    install_oidc(monkeypatch, _routes_for(K8S_ISSUER, '/openid/v1/jwks'))
    status, body = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': _sign(_k8s_claims()),
        'identity_type': 'kubernetes',
        'metadata': {'issuer_url': K8S_ISSUER},
        'policy_request': policy_request(),
    })
    assert status == 200, body
    assert body['credentials']['AccessKeyId']

    blocked, blocked_body = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': _sign({**_k8s_claims(), 'iss': 'https://evil.example.com'}),
        'identity_type': 'kubernetes',
        'metadata': {'issuer_url': 'https://evil.example.com'},
        'policy_request': policy_request(),
    })
    assert blocked == 401, blocked_body

    put_tenant(aws, oidc_issuers=['https://127.0.0.1'])
    local, local_body = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': _sign(_k8s_claims()),
        'identity_type': 'kubernetes',
        'metadata': {'issuer_url': 'https://127.0.0.1'},
        'policy_request': policy_request(),
    })
    assert local == 401, local_body


def test_sandbox_identity_from_parent_session(aws, monkeypatch):
    put_tenant(aws, credential_mode='mint_credentials')
    status, parent = issue(monkeypatch, aws, _sign(_github_claims()))
    assert status == 200, parent

    minted, sandbox = invoke('POST', '/v1/sandbox/tokens', {
        'session_id': parent['session_id'],
        'sandbox_id': 'child-1',
        'ttl': 900,
    })
    assert minted == 200, sandbox

    child_status, child = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': sandbox['identity_token'],
        'identity_type': 'sandbox_jwt',
        'metadata': {'parent_session_id': parent['session_id']},
        'policy_request': policy_request(ttl=900),
    })
    assert child_status == 200, child
    assert child['session_id'] != parent['session_id']
    assert child['credentials']['AccessKeyId']


def test_laptop_identity_from_github_exchange(aws, monkeypatch):
    put_tenant(aws, credential_mode='mint_credentials')
    install_github_user(monkeypatch, 'octocat')
    started, start_body = invoke('POST', '/v1/auth/laptop/start', {'tenant_id': 'tenant-a'})
    assert started == 200, start_body

    exchanged, exchange_body = invoke('POST', '/v1/auth/laptop/exchange', {
        'state_token': start_body['state_token'],
        'github_access_token': 'gho_test',
    })
    assert exchanged == 200, exchange_body

    status, body = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': exchange_body['identity_token'],
        'identity_type': 'laptop_agent',
        'policy_request': policy_request(),
    })
    assert status == 200, body
    assert body['credentials']['AccessKeyId']


def _approver_token(aws, monkeypatch):
    install_github_user(monkeypatch, 'secadmin')
    started, start_body = invoke('POST', '/v1/auth/laptop/start', {'tenant_id': 'tenant-a'})
    assert started == 200, start_body
    exchanged, exchange_body = invoke('POST', '/v1/auth/laptop/exchange', {
        'state_token': start_body['state_token'],
        'github_access_token': 'gho_approver',
    })
    assert exchanged == 200, exchange_body
    return exchange_body['identity_token']


def test_approval_requires_a_different_authorized_approver(aws, monkeypatch):
    put_tenant(
        aws,
        credential_mode='mint_credentials',
        require_approval=True,
        approvers=['laptop_agent:secadmin', 'github_actions:org/repo:octocat'],
    )
    install_oidc(monkeypatch, _routes_for(GITHUB_ISSUER, '/.well-known/jwks'))
    github = _sign(_github_claims())
    requested, pending = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': github,
        'identity_type': 'github_actions',
        'source_identity': 'laptop_agent:secadmin',
        'policy_request': policy_request(),
    })
    assert requested == 200, pending
    assert pending['status'] == 'approval_required'
    approval_id = pending['approval_id']

    missing, missing_body = invoke('POST', f'/v1/approvals/{approval_id}/approve', {'approver': 'octocat'})
    assert missing == 401, missing_body

    own, own_body = invoke('POST', f'/v1/approvals/{approval_id}/approve', {
        'identity_token': github,
        'identity_type': 'github_actions',
    })
    assert own == 403, own_body
    assert 'own request' in own_body['error']

    approver = _approver_token(aws, monkeypatch)
    approved, approved_body = invoke('POST', f'/approve/{approval_id}', {
        'identity_token': approver,
        'identity_type': 'laptop_agent',
    })
    assert approved == 200, approved_body
    assert approved_body['responded_by'] == 'laptop_agent:secadmin'

    swapped, swapped_body = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': github,
        'identity_type': 'github_actions',
        'approval_token': approval_id,
        'policy_request': policy_request(actions=['PutObject']),
    })
    assert swapped == 400, swapped_body
    assert 'hash' in swapped_body['error']

    granted, session = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': github,
        'identity_type': 'github_actions',
        'approval_token': approval_id,
        'policy_request': policy_request(),
    })
    assert granted == 200, session
    assert session['credentials']['AccessKeyId']

    reused, reused_body = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': github,
        'identity_type': 'github_actions',
        'approval_token': approval_id,
        'policy_request': policy_request(),
    })
    assert reused == 400, reused_body

    requested_again, pending_again = invoke('POST', '/v1/credentials', {
        'tenant_id': 'tenant-a',
        'identity_token': github,
        'identity_type': 'github_actions',
        'policy_request': policy_request(),
    })
    assert requested_again == 200, pending_again
    denied, denied_body = invoke('POST', f"/v1/approvals/{pending_again['approval_id']}/deny", {
        'identity_token': approver,
        'identity_type': 'laptop_agent',
    })
    assert denied == 200, denied_body
    assert denied_body['status'] == 'denied'
    assert denied_body['responded_by'] == 'laptop_agent:secadmin'


def test_audit_export_verifies_and_checkpoint_signature_checks(aws, monkeypatch):
    put_tenant(aws, credential_mode='mint_credentials')
    status, body = issue(monkeypatch, aws, _sign(_github_claims()))
    assert status == 200, body

    from src.audit import AuditLogger
    logger = AuditLogger()
    assert logger.verify_chain('tenant-a')

    table = aws['dynamodb'].Table('assumebound-audit-log')
    stored = table.query(
        IndexName='tenant-timestamp-index',
        KeyConditionExpression='tenant_id = :tid',
        ExpressionAttributeValues={':tid': 'tenant-a'},
    )['Items']
    assert stored
    verifier = AuditLogVerifier()
    assert verifier._verify_entry_hash(stored[0]) is True

    start = (datetime.utcnow() - timedelta(hours=1)).isoformat()
    end = (datetime.utcnow() + timedelta(hours=1)).isoformat()
    exported, export_body = invoke('GET', '/v1/audit/export', query={
        'tenant_id': 'tenant-a',
        'start_date': start,
        'end_date': end,
    })
    assert exported == 200, export_body
    bucket, key = export_body['export_path'].replace('s3://', '').split('/', 1)
    payload = json.loads(aws['s3'].get_object(Bucket=bucket, Key=key)['Body'].read())
    checked = verifier.verify_export(payload)
    assert checked['valid'] is True
    assert checked['entry_count'] >= 1

    payload['entries'][0]['entry_hash'] = '0' * 64
    tampered = verifier.verify_export(payload)
    assert tampered['valid'] is False

    checkpoint = logger.create_checkpoint('tenant-a')
    public = aws['kms'].get_public_key(KeyId=aws['signing_key_id'])['PublicKey']
    pem = serialization.load_der_public_key(public).public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    assert verifier.verify_checkpoint(json.loads(checkpoint.model_dump_json()), pem) is True


def test_stream_handler_signs_checkpoint_from_stored_count(aws, monkeypatch):
    """The stream trigger signs when the durable log crosses a batch boundary."""
    put_tenant(aws, credential_mode='mint_credentials')
    status, body = issue(monkeypatch, aws, _sign(_github_claims()))
    assert status == 200, body

    import src.audit_checkpoint as checkpoint

    monkeypatch.setattr(checkpoint, 'CHECKPOINT_BATCH_SIZE', 1)
    result = checkpoint.handler({
        'Records': [{
            'eventName': 'INSERT',
            'dynamodb': {'NewImage': {'tenant_id': {'S': 'tenant-a'}}},
        }],
    }, None)
    assert result['statusCode'] == 200

    listed = aws['s3'].list_objects_v2(
        Bucket='assumebound-audit-123456789012',
        Prefix='checkpoints/tenant-a/',
    )
    assert listed.get('KeyCount', 0) >= 1
