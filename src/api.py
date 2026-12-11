"""Main API handler for AssumeBound."""
import json
import os
from datetime import datetime
from typing import Any, Dict, Optional

import boto3
from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver
from aws_lambda_powertools.utilities.typing import LambdaContext
from pydantic import ValidationError

from approvals import ApprovalManager
from audit import AuditLogger
from auth import IdentityVerifier
from broker import CredentialBroker
from models import (
    AssumeRoleRequest,
    BrokeredCallRequest,
    CredentialMode,
    IdentityType,
    Tenant,
)
from utils.config import config
from utils.exceptions import (
    AssumeBoundError,
    AuthenticationError,
    AuthorizationError,
    TenantNotFoundError,
    ApprovalInvalidError,
)
from utils.time import epoch_seconds, to_naive_utc

logger = Logger()
tracer = Tracer()
app = APIGatewayHttpResolver()


class _LazyTable:
    """Resolve a DynamoDB table on each call so tests and moto see the active client."""

    def __init__(self, env_name: str, default: str):
        self._env_name = env_name
        self._default = default

    def _resolve(self):
        name = os.environ.get(self._env_name, self._default)
        return boto3.resource('dynamodb').Table(name)

    def __getattr__(self, item: str):
        return getattr(self._resolve(), item)


tenants_table = _LazyTable('TENANTS_TABLE', 'assumebound-tenants')
sessions_table = _LazyTable('SESSIONS_TABLE', 'assumebound-sessions')

identity_verifier = IdentityVerifier()
credential_broker = CredentialBroker()
audit_logger = AuditLogger()
approval_manager = ApprovalManager()


def _body() -> Dict[str, Any]:
    body = app.current_event.json_body
    if isinstance(body, dict):
        return body
    return {}


def _http_error(exc: AssumeBoundError):
    if isinstance(exc, AuthenticationError):
        status = 401
    elif isinstance(exc, AuthorizationError):
        status = 403
    elif isinstance(exc, TenantNotFoundError):
        status = 404
    else:
        status = 400
    return {'error': str(exc)}, status


def _verified_identity(body: Dict[str, Any], tenant: Tenant) -> tuple:
    token = body.get('identity_token')
    raw_type = body.get('identity_type')
    if not token or not raw_type:
        raise AuthenticationError("Identity token and identity_type are required")
    try:
        identity_type = IdentityType(raw_type)
    except ValueError as exc:
        raise AuthenticationError(f"Unsupported identity type: {raw_type}") from exc
    if identity_type not in tenant.allowed_identity_types:
        raise AuthenticationError(
            f"Identity type not allowed for tenant: {identity_type.value}"
        )
    claims = identity_verifier.verify_identity(
        token,
        identity_type,
        body.get('metadata') or {},
        tenant.oidc_issuers,
    )
    source_identity = identity_verifier.extract_source_identity(claims)
    return identity_type, claims, source_identity


@app.post("/assume-role")
@app.post("/v1/credentials")
@tracer.capture_method
def create_credentials():
    """Assume role and create a session."""
    try:
        body = _body()
        request = AssumeRoleRequest(**body)
        tenant = get_tenant(request.tenant_id)

        identity_type, identity_claims, source_identity = _verified_identity(body, tenant)

        active_sessions = get_active_session_count(tenant.tenant_id)
        agent_limit = int(tenant.metadata.get('max_agents', 3))
        if active_sessions >= agent_limit:
            audit_logger.log_event(
                tenant_id=tenant.tenant_id,
                event_type='tier_limit_exceeded',
                identity_type=identity_type,
                source_identity=source_identity,
                action='assume_role',
                result='rejected',
                metadata={
                    'reason': 'max_agents_exceeded',
                    'active': active_sessions,
                    'limit': agent_limit,
                },
            )
            return {'error': 'Tier limit exceeded: maximum concurrent agents reached'}, 429

        if identity_type == IdentityType.SANDBOX_JWT:
            max_ttl = int(identity_claims.get('max_ttl') or 0)
            if request.policy_request.ttl > max_ttl:
                raise AuthorizationError("Sandbox session TTL exceeds the parent grant")

        compiled = credential_broker.policy_compiler.compile_policy(request.policy_request)
        policy_hash = credential_broker.policy_compiler.compute_policy_hash(compiled)
        policy_summary = {
            'actions': [action.model_dump() for action in request.policy_request.actions],
            'resources': [resource.model_dump() for resource in request.policy_request.resources],
            'ttl': request.policy_request.ttl,
            'policy_hash': policy_hash,
        }

        if tenant.require_approval and not request.approval_token:
            approval = approval_manager.request_approval(
                tenant,
                "pending-session",
                policy_summary,
                requested_by=source_identity,
            )
            audit_logger.log_event(
                tenant_id=tenant.tenant_id,
                event_type='approval_requested',
                identity_type=identity_type,
                source_identity=source_identity,
                action='assume_role',
                result='approval_required',
                metadata={'approval_id': approval.approval_id},
            )
            return {
                'status': 'approval_required',
                'approval_id': approval.approval_id,
                'expires_at': approval.expires_at.isoformat(),
            }

        if request.approval_token:
            approval_manager.check_approval(request.approval_token, policy_hash)

        session = credential_broker.assume_role(
            tenant,
            request.policy_request,
            source_identity,
            identity_type=identity_type,
            identity_claims=identity_claims,
        )
        store_session(session)

        audit_logger.log_event(
            tenant_id=tenant.tenant_id,
            session_id=session.session_id,
            event_type='session_created',
            identity_type=identity_type,
            source_identity=source_identity,
            action='assume_role',
            result='success',
            metadata={
                'policy_hash': session.policy_hash,
                'ttl': session.ttl,
                'credential_mode': session.credential_mode.value,
            },
        )

        response = {
            'session_id': session.session_id,
            'expires_at': session.expires_at.isoformat(),
            'credential_mode': session.credential_mode.value,
        }
        if session.credential_mode == CredentialMode.MINT_CREDENTIALS:
            response['credentials'] = session.credentials
        return response

    except ValidationError:
        return {'error': 'Invalid request'}, 400
    except AssumeBoundError as exc:
        logger.warning("Assume role error: %s", exc)
        return _http_error(exc)
    except Exception:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.post("/brokered-call")
@app.post("/v1/actions")
@tracer.capture_method
def execute_action():
    """Make a brokered AWS API call."""
    try:
        body = _body()
        request = BrokeredCallRequest(**body)
        session = get_session(request.session_id)

        if not session:
            return {'error': 'Session not found'}, 404

        tenant = get_tenant(session.tenant_id)

        result = credential_broker.make_brokered_call(
            session,
            request.service,
            request.action,
            request.parameters,
        )

        audit_logger.log_event(
            tenant_id=tenant.tenant_id,
            session_id=session.session_id,
            event_type='brokered_call',
            identity_type=session.identity_type,
            source_identity=session.source_identity,
            action=f"{request.service}:{request.action}",
            resource=request.parameters.get('Bucket') or request.parameters.get('TableName'),
            result='success',
            metadata={'parameters': request.parameters},
        )
        return {'result': result}

    except ValidationError:
        return {'error': 'Invalid request'}, 400
    except AssumeBoundError as exc:
        logger.warning("Brokered call error: %s", exc)
        return _http_error(exc)
    except Exception:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.post("/approve/<approval_id>")
@app.post("/v1/approvals/<approval_id>/approve")
@tracer.capture_method
def approve_request(approval_id: str):
    """Approve a credential request as a different authorized identity."""
    try:
        body = _body()
        approval = approval_manager.get_approval(approval_id)
        if not approval:
            raise ApprovalInvalidError("Approval not found")
        tenant = get_tenant(approval.tenant_id)
        _, _, approver = _verified_identity(body, tenant)
        approval = approval_manager.approve_request(
            approval_id,
            approver,
            authorized_approvers=tenant.approvers,
        )
        audit_logger.log_event(
            tenant_id=approval.tenant_id,
            event_type='approval_granted',
            identity_type=IdentityType(body.get('identity_type')),
            source_identity=approver,
            action='approve',
            result='success',
            metadata={'approval_id': approval_id},
        )
        return {
            'status': 'approved',
            'approval_id': approval_id,
            'responded_by': approver,
        }
    except AssumeBoundError as exc:
        logger.warning("Approval error: %s", exc)
        return _http_error(exc)
    except Exception:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.post("/deny/<approval_id>")
@app.post("/v1/approvals/<approval_id>/deny")
@tracer.capture_method
def deny_request(approval_id: str):
    """Deny a credential request as a different authorized identity."""
    try:
        body = _body()
        approval = approval_manager.get_approval(approval_id)
        if not approval:
            raise ApprovalInvalidError("Approval not found")
        tenant = get_tenant(approval.tenant_id)
        _, _, denier = _verified_identity(body, tenant)
        approval = approval_manager.deny_request(
            approval_id,
            denier,
            authorized_approvers=tenant.approvers,
        )
        audit_logger.log_event(
            tenant_id=approval.tenant_id,
            event_type='approval_denied',
            identity_type=IdentityType(body.get('identity_type')),
            source_identity=denier,
            action='deny',
            result='success',
            metadata={'approval_id': approval_id},
        )
        return {
            'status': 'denied',
            'approval_id': approval_id,
            'responded_by': denier,
        }
    except AssumeBoundError as exc:
        logger.warning("Denial error: %s", exc)
        return _http_error(exc)
    except Exception:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.post("/v1/auth/laptop/start")
@tracer.capture_method
def start_laptop_login():
    """Begin a laptop-agent GitHub login."""
    try:
        body = _body()
        tenant_id = body.get('tenant_id')
        if not tenant_id:
            return {'error': 'tenant_id required'}, 400
        tenant = get_tenant(tenant_id)
        if IdentityType.LAPTOP_AGENT not in tenant.allowed_identity_types:
            raise AuthenticationError("Laptop agents are not allowed for this tenant")
        return identity_verifier.laptop.initiate_github_login(tenant.tenant_id)
    except AssumeBoundError as exc:
        return _http_error(exc)
    except Exception:
        logger.exception("Laptop login error")
        return {'error': 'Internal server error'}, 500


@app.post("/v1/auth/laptop/exchange")
@tracer.capture_method
def exchange_laptop_login():
    """Exchange a GitHub access token for a laptop agent token."""
    try:
        body = _body()
        state_token = body.get('state_token')
        github_access_token = body.get('github_access_token')
        if not state_token or not github_access_token:
            return {'error': 'state_token and github_access_token required'}, 400
        token = identity_verifier.laptop.exchange_github_code(state_token, github_access_token)
        return {'identity_token': token, 'identity_type': 'laptop_agent'}
    except AssumeBoundError as exc:
        return _http_error(exc)
    except Exception:
        logger.exception("Laptop exchange error")
        return {'error': 'Internal server error'}, 500


@app.post("/v1/sandbox/tokens")
@tracer.capture_method
def mint_sandbox_token():
    """Mint a sandbox JWT for an existing parent session."""
    try:
        body = _body()
        session_id = body.get('session_id')
        sandbox_id = body.get('sandbox_id')
        if not session_id or not sandbox_id:
            return {'error': 'session_id and sandbox_id required'}, 400
        ttl = int(body.get('ttl', 900))
        scopes = body.get('scopes') or []
        token = identity_verifier.sandbox.mint_sandbox_jwt(session_id, sandbox_id, ttl, scopes)
        return {
            'identity_token': token,
            'identity_type': 'sandbox_jwt',
            'parent_session_id': session_id,
        }
    except AssumeBoundError as exc:
        return _http_error(exc)
    except Exception:
        logger.exception("Sandbox mint error")
        return {'error': 'Internal server error'}, 500


@app.get("/audit/export")
@app.get("/v1/audit/export")
@tracer.capture_method
def export_audit():
    """Export audit log for a tenant."""
    try:
        params = app.current_event.query_string_parameters or {}
        tenant_id = params.get('tenant_id')
        start_raw = params.get('start_date')
        end_raw = params.get('end_date')
        if not tenant_id or not start_raw or not end_raw:
            return {'error': 'tenant_id, start_date, and end_date required'}, 400
        start_date = datetime.fromisoformat(start_raw)
        end_date = datetime.fromisoformat(end_raw)
        s3_path = audit_logger.export_audit_log(tenant_id, start_date, end_date)
        return {
            'export_path': s3_path,
            'tenant_id': tenant_id,
            'start_date': start_date.isoformat(),
            'end_date': end_date.isoformat(),
        }
    except Exception:
        logger.exception("Export error")
        return {'error': 'Internal server error'}, 500


@app.get("/health")
@app.get("/v1/health")
def health_check():
    """Health check endpoint."""
    return {'status': 'healthy', 'timestamp': datetime.utcnow().isoformat()}


def _as_list(value: Any) -> list:
    if not value:
        return []
    if isinstance(value, str):
        parsed = json.loads(value)
        return list(parsed)
    return [str(item) for item in value]


def _parse_dt(value: str) -> datetime:
    return to_naive_utc(datetime.fromisoformat(value.replace('Z', '+00:00')))


def get_tenant(tenant_id: str) -> Tenant:
    """Get tenant from DynamoDB."""
    try:
        response = tenants_table.get_item(Key={'tenant_id': tenant_id})
        if 'Item' not in response:
            raise TenantNotFoundError(f"Tenant not found: {tenant_id}")

        item = response['Item']
        raw_meta = item.get('metadata', '{}')
        if isinstance(raw_meta, str):
            metadata = json.loads(raw_meta) if raw_meta else {}
        else:
            metadata = dict(raw_meta)
        if 'max_agents' not in metadata and item.get('max_agents') is not None:
            metadata['max_agents'] = int(item['max_agents'])

        issuers = item.get('oidc_issuers') or item.get('identity_issuers') or []
        return Tenant(
            tenant_id=item['tenant_id'],
            name=item['name'],
            role_arn=item['role_arn'],
            external_id=item['external_id'],
            credential_mode=CredentialMode(item.get('credential_mode', 'brokered_call')),
            allowed_identity_types=[
                IdentityType(identity)
                for identity in (item.get('allowed_identity_types') or ['github_actions'])
            ],
            max_session_duration=int(item.get('max_session_duration', 3600)),
            require_approval=bool(item.get('require_approval', False)),
            slack_webhook_url=item.get('slack_webhook_url'),
            created_at=_parse_dt(item['created_at']),
            updated_at=_parse_dt(item['updated_at']),
            metadata=metadata,
            approvers=_as_list(item.get('approvers')),
            oidc_issuers=_as_list(issuers),
        )
    except TenantNotFoundError:
        raise
    except AssumeBoundError:
        raise
    except Exception as exc:
        raise TenantNotFoundError(f"Failed to get tenant: {str(exc)}")


def store_session(session) -> None:
    """Store session in DynamoDB."""
    item = {
        'session_id': session.session_id,
        'tenant_id': session.tenant_id,
        'identity_type': session.identity_type.value,
        'identity_claims': json.dumps(session.identity_claims, default=str),
        'source_identity': session.source_identity,
        'policy_hash': session.policy_hash,
        'created_at': int(session.created_at.timestamp() * 1000),
        'expires_at': to_naive_utc(session.expires_at).isoformat(),
        'ttl': epoch_seconds(session.expires_at),
        'session_ttl': int(session.ttl),
        'credential_mode': session.credential_mode.value,
    }
    if session.credentials:
        item['credentials'] = json.dumps(session.credentials)
    if session.policy is not None:
        item['policy'] = json.dumps(session.policy)
    if session.sandbox_signing_key:
        item['sandbox_signing_key'] = session.sandbox_signing_key
    sessions_table.put_item(Item=item)


def get_session(session_id: str):
    """Get session from DynamoDB."""
    try:
        response = sessions_table.get_item(Key={'session_id': session_id})
        if 'Item' not in response:
            return None

        item = response['Item']
        from models import Session

        created_raw = item['created_at']
        if isinstance(created_raw, str):
            created_at = _parse_dt(created_raw)
        else:
            created_at = datetime.utcfromtimestamp(int(created_raw) / 1000)
        expires_at = _parse_dt(item['expires_at'])
        if item.get('session_ttl') is not None:
            ttl = int(item['session_ttl'])
        else:
            ttl = max(0, int((expires_at - created_at).total_seconds()))

        return Session(
            session_id=item['session_id'],
            tenant_id=item['tenant_id'],
            identity_type=IdentityType(item['identity_type']),
            identity_claims=json.loads(item['identity_claims']),
            source_identity=item['source_identity'],
            policy_hash=item['policy_hash'],
            created_at=created_at,
            expires_at=expires_at,
            ttl=ttl,
            credential_mode=CredentialMode(item['credential_mode']),
            credentials=json.loads(item['credentials']) if item.get('credentials') else None,
            policy=json.loads(item['policy']) if item.get('policy') else None,
            sandbox_signing_key=item.get('sandbox_signing_key'),
        )
    except Exception:
        logger.exception("Failed to load session %s", session_id)
        return None


def get_active_session_count(tenant_id: str) -> int:
    """Count sessions for a tenant that have not expired."""
    try:
        now = datetime.utcnow().isoformat()
        response = sessions_table.query(
            IndexName='tenant-index',
            KeyConditionExpression='tenant_id = :tid',
            FilterExpression='expires_at > :now',
            ExpressionAttributeValues={
                ':tid': tenant_id,
                ':now': now,
            },
            Select='COUNT',
        )
        return int(response.get('Count', 0))
    except Exception:
        logger.exception("Failed to count sessions for %s", tenant_id)
        return 0


@logger.inject_lambda_context
@tracer.capture_lambda_handler
def handler(event: dict, context: LambdaContext) -> dict:
    """Lambda handler."""
    return app.resolve(event, context)
