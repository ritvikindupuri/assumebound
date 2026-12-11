"""Broker, approval, and audit tests against moto."""
from datetime import datetime

import pytest

from src.approvals import ApprovalManager
from src.audit import AuditLogger
from src.broker import CredentialBroker
from src.models import (
    CredentialMode,
    IdentityType,
    PolicyAction,
    PolicyResource,
    SessionPolicyRequest,
    Tenant,
)
from utils.exceptions import ApprovalInvalidError, AuthorizationError


def _tenant(**overrides):
    data = dict(
        tenant_id='test-tenant',
        name='Test Tenant',
        role_arn='arn:aws:iam::123456789012:role/test-role',
        external_id='test-external-id-12345678901234567890',
        credential_mode=CredentialMode.BROKERED_CALL,
        allowed_identity_types=[IdentityType.GITHUB_ACTIONS],
        max_session_duration=3600,
        require_approval=False,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    data.update(overrides)
    return Tenant(**data)


def _policy(ttl=3600):
    return SessionPolicyRequest(
        actions=[PolicyAction(service='s3', actions=['GetObject'])],
        resources=[PolicyResource(resource_type='bucket', arns=['arn:aws:s3:::test-bucket/*'])],
        ttl=ttl,
    )


def test_assume_role_succeeds_and_brokered_call_uses_stored_keys(aws):
    """STS success must produce a session, including keys for brokered mode."""
    broker = CredentialBroker()
    session = broker.assume_role(
        _tenant(),
        _policy(),
        'github_actions:test/repo:testuser',
        identity_type=IdentityType.GITHUB_ACTIONS,
    )

    assert session.session_id
    assert session.identity_type == IdentityType.GITHUB_ACTIONS
    assert session.credentials['AccessKeyId']
    assert session.credentials['SecretAccessKey']
    assert session.sandbox_signing_key

    result = broker.make_brokered_call(
        session,
        's3',
        'GetObject',
        {'Bucket': 'test-bucket', 'Key': 'hello.txt'},
    )
    assert result['Body'] == 'hello'


def test_audit_log_chain(aws):
    """Hash chain links entries and verifies."""
    logger = AuditLogger()
    entry1 = logger.log_event(
        tenant_id='test-tenant',
        event_type='test',
        identity_type=IdentityType.GITHUB_ACTIONS,
        source_identity='test-user',
        action='test-action',
        result='success',
    )
    entry2 = logger.log_event(
        tenant_id='test-tenant',
        event_type='test',
        identity_type=IdentityType.GITHUB_ACTIONS,
        source_identity='test-user',
        action='test-action',
        result='success',
    )

    assert entry1.previous_hash == logger.GENESIS_HASH
    assert entry2.previous_hash == entry1.entry_hash
    assert logger.verify_chain('test-tenant')


def test_approval_matches_policy_hash_and_rejects_self_approval(aws):
    """Approvals bind to the compiled policy hash and require another approver."""
    manager = ApprovalManager()
    tenant = _tenant()
    policy_summary = {
        'actions': [{'service': 's3', 'actions': ['GetObject']}],
        'resources': [{'resource_type': 'bucket', 'arns': ['arn:aws:s3:::bucket/*']}],
        'ttl': 3600,
        'policy_hash': 'abc123',
    }

    approval = manager.request_approval(
        tenant,
        'test-session',
        policy_summary,
        requested_by='github_actions:org/repo:agent',
    )
    assert approval.status.value == 'pending'
    assert approval.request_hash == 'abc123'

    with pytest.raises(AuthorizationError, match='own request'):
        manager.approve_request(
            approval.approval_id,
            'github_actions:org/repo:agent',
            authorized_approvers=['github_actions:org/repo:agent', 'laptop_agent:secadmin'],
        )

    approved = manager.approve_request(
        approval.approval_id,
        'laptop_agent:secadmin',
        authorized_approvers=['laptop_agent:secadmin'],
    )
    assert approved.status.value == 'approved'
    assert approved.responded_by == 'laptop_agent:secadmin'

    with pytest.raises(ApprovalInvalidError, match='hash'):
        manager.check_approval(approval.approval_id, 'different-hash')

    checked = manager.check_approval(approval.approval_id, 'abc123')
    assert checked.status.value == 'used'
