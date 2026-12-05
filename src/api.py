"""Main API handler for AssumeBound."""
import json
import boto3
from typing import Dict, Any, Optional
from datetime import datetime
from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver
from aws_lambda_powertools.utilities.typing import LambdaContext

from models import (
    Tenant, AssumeRoleRequest, BrokeredCallRequest, 
    IdentityType, SessionPolicyRequest, CredentialMode
)
from auth import IdentityVerifier
from broker import CredentialBroker
from audit import AuditLogger
from approvals import ApprovalManager
from quota import QuotaManager
from utils.config import config
from utils.exceptions import (
    AssumeBoundError, AuthenticationError, AuthorizationError,
    TenantNotFoundError, ApprovalRequiredError, QuotaExceededError
)

logger = Logger()
tracer = Tracer()
app = APIGatewayHttpResolver()

dynamodb = boto3.resource('dynamodb')
tenants_table = dynamodb.Table(config.TENANTS_TABLE)
sessions_table = dynamodb.Table(config.SESSIONS_TABLE)

identity_verifier = IdentityVerifier()
credential_broker = CredentialBroker()
audit_logger = AuditLogger()
approval_manager = ApprovalManager()
quota_manager = QuotaManager()


@app.post("/v1/credentials")
@tracer.capture_method
def create_credentials():
    """Assume role and create a session."""
    try:
        body = app.current_event.json_body
        request = AssumeRoleRequest(**body)
        
        tenant = get_tenant(request.tenant_id)
        
        # Check tier limits
        active_sessions = get_active_session_count(tenant.tenant_id)
        if active_sessions >= tenant.metadata.get('max_agents', 3):
            audit_logger.log_event(
                tenant_id=tenant.tenant_id,
                event_type='tier_limit_exceeded',
                identity_type=IdentityType.GITHUB_ACTIONS,
                source_identity='unknown',
                action='assume_role',
                result='rejected',
                metadata={'reason': 'max_agents_exceeded', 'active': active_sessions, 'limit': tenant.metadata.get('max_agents', 3)},
            )
            return {'error': 'Tier limit exceeded: maximum concurrent agents reached'}, 429
        
        quota_manager.check_and_increment(tenant)
        
        identity_type = IdentityType(body.get('identity_type', 'github_actions'))
        metadata = body.get('metadata', {})
        
        identity_claims = identity_verifier.verify_identity(
            request.identity_token,
            identity_type,
            metadata
        )
        
        source_identity = request.source_identity or identity_verifier.extract_source_identity(identity_claims)
        
        policy_hash = credential_broker.policy_compiler.compute_policy_hash(
            credential_broker.policy_compiler.compile_policy(request.policy_request)
        )
        
        policy_summary = {
            'actions': [a.model_dump() for a in request.policy_request.actions],
            'resources': [r.model_dump() for r in request.policy_request.resources],
            'ttl': request.policy_request.ttl,
            'policy_hash': policy_hash,
        }
        
        if tenant.require_approval and not request.approval_token:
            approval = approval_manager.request_approval(
                tenant,
                "pending-session",
                policy_summary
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
            source_identity
        )
        
        session.identity_type = identity_type
        session.identity_claims = identity_claims
        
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
    
    except AssumeBoundError as e:
        logger.exception("Assume role error")
        return {'error': str(e)}, 400
    except Exception as e:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.post("/v1/actions")
@tracer.capture_method
def execute_action():
    """Make a brokered AWS API call."""
    try:
        body = app.current_event.json_body
        request = BrokeredCallRequest(**body)
        
        session = get_session(request.session_id)
        
        if not session:
            return {'error': 'Session not found'}, 404
        
        tenant = get_tenant(session.tenant_id)
        
        result = credential_broker.make_brokered_call(
            session,
            request.service,
            request.action,
            request.parameters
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
    
    except AssumeBoundError as e:
        logger.exception("Brokered call error")
        return {'error': str(e)}, 400
    except Exception as e:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.post("/v1/approvals/<approval_id>/approve")
@tracer.capture_method
def approve_request(approval_id: str):
    """Approve a credential request."""
    try:
        body = app.current_event.json_body
        approver = body.get('approver', 'unknown')
        
        approval = approval_manager.approve_request(approval_id, approver)
        
        audit_logger.log_event(
            tenant_id=approval.tenant_id,
            event_type='approval_granted',
            identity_type=IdentityType.LAPTOP_AGENT,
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
    
    except AssumeBoundError as e:
        logger.exception("Approval error")
        return {'error': str(e)}, 400
    except Exception as e:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.post("/v1/approvals/<approval_id>/deny")
@tracer.capture_method
def deny_request(approval_id: str):
    """Deny a credential request."""
    try:
        body = app.current_event.json_body
        denier = body.get('denier', 'unknown')
        
        approval = approval_manager.deny_request(approval_id, denier)
        
        audit_logger.log_event(
            tenant_id=approval.tenant_id,
            event_type='approval_denied',
            identity_type=IdentityType.LAPTOP_AGENT,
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
    
    except AssumeBoundError as e:
        logger.exception("Denial error")
        return {'error': str(e)}, 400
    except Exception as e:
        logger.exception("Unexpected error")
        return {'error': 'Internal server error'}, 500


@app.get("/v1/audit/export")
@tracer.capture_method
def export_audit():
    """Export audit log for a tenant."""
    try:
        params = app.current_event.query_string_parameters or {}
        tenant_id = params.get('tenant_id')
        start_date = datetime.fromisoformat(params.get('start_date'))
        end_date = datetime.fromisoformat(params.get('end_date'))
        
        if not tenant_id:
            return {'error': 'tenant_id required'}, 400
        
        s3_path = audit_logger.export_audit_log(tenant_id, start_date, end_date)
        
        return {
            'export_path': s3_path,
            'tenant_id': tenant_id,
            'start_date': start_date.isoformat(),
            'end_date': end_date.isoformat(),
        }
    
    except Exception as e:
        logger.exception("Export error")
        return {'error': 'Internal server error'}, 500


@app.get("/v1/health")
def health_check():
    """Health check endpoint."""
    return {'status': 'healthy', 'timestamp': datetime.utcnow().isoformat()}


@app.get("/v1/quota/<tenant_id>")
@tracer.capture_method
def get_quota(tenant_id: str):
    """Get quota usage for a tenant."""
    try:
        usage = quota_manager.get_usage(tenant_id)
        
        if not usage:
            return {'error': 'Usage not found'}, 404
        
        return {
            'tenant_id': usage.tenant_id,
            'period': usage.period,
            'call_count': usage.call_count,
            'limit': usage.limit,
            'remaining': max(0, usage.limit - usage.call_count),
        }
    
    except Exception as e:
        logger.exception("Quota check error")
        return {'error': 'Internal server error'}, 500


def get_tenant(tenant_id: str) -> Tenant:
    """Get tenant from DynamoDB."""
    try:
        response = tenants_table.get_item(Key={'tenant_id': tenant_id})
        
        if 'Item' not in response:
            raise TenantNotFoundError(f"Tenant not found: {tenant_id}")
        
        item = response['Item']
        return Tenant(
            tenant_id=item['tenant_id'],
            name=item['name'],
            role_arn=item['role_arn'],
            external_id=item['external_id'],
            credential_mode=CredentialMode(item.get('credential_mode', 'brokered_call')),
            allowed_identity_types=[IdentityType(t) for t in item.get('allowed_identity_types', ['github_actions'])],
            max_session_duration=item.get('max_session_duration', 3600),
            require_approval=item.get('require_approval', False),
            slack_webhook_url=item.get('slack_webhook_url'),
            free_tier_limit=item.get('free_tier_limit', 1000),
            created_at=datetime.fromisoformat(item['created_at']),
            updated_at=datetime.fromisoformat(item['updated_at']),
            metadata=json.loads(item.get('metadata', '{}')),
        )
    except TenantNotFoundError:
        raise
    except Exception as e:
        raise TenantNotFoundError(f"Failed to get tenant: {str(e)}")


def store_session(session) -> None:
    """Store session in DynamoDB."""
    item = {
        'session_id': session.session_id,
        'tenant_id': session.tenant_id,
        'identity_type': session.identity_type.value,
        'identity_claims': json.dumps(session.identity_claims),
        'source_identity': session.source_identity,
        'policy_hash': session.policy_hash,
        'created_at': session.created_at.isoformat(),
        'expires_at': session.expires_at.isoformat(),
        'ttl': int(session.expires_at.timestamp()),
        'credential_mode': session.credential_mode.value,
    }
    
    if session.credentials:
        item['credentials'] = json.dumps(session.credentials)
    
    sessions_table.put_item(Item=item)


def get_session(session_id: str):
    """Get session from DynamoDB."""
    try:
        response = sessions_table.get_item(Key={'session_id': session_id})
        
        if 'Item' not in response:
            return None
        
        item = response['Item']
        
        from models import Session
        return Session(
            session_id=item['session_id'],
            tenant_id=item['tenant_id'],
            identity_type=IdentityType(item['identity_type']),
            identity_claims=json.loads(item['identity_claims']),
            source_identity=item['source_identity'],
            policy_hash=item['policy_hash'],
            created_at=datetime.fromisoformat(item['created_at']),
            expires_at=datetime.fromisoformat(item['expires_at']),
            ttl=item['ttl'],
            credential_mode=CredentialMode(item['credential_mode']),
            credentials=json.loads(item['credentials']) if item.get('credentials') else None,
        )
    except Exception:
        return None


def get_active_session_count(tenant_id: str) -> int:
    """Count active sessions for a tenant."""
    try:
        now = datetime.utcnow()
        response = sessions_table.query(
            IndexName='tenant-index',
            KeyConditionExpression='tenant_id = :tid',
            FilterExpression='expires_at > :now',
            ExpressionAttributeValues={
                ':tid': tenant_id,
                ':now': now.isoformat(),
            },
            Select='COUNT',
        )
        return response['Count']
    except Exception:
        return 0


@logger.inject_lambda_context
@tracer.capture_lambda_handler
def handler(event: dict, context: LambdaContext) -> dict:
    """Lambda handler."""
    return app.resolve(event, context)
