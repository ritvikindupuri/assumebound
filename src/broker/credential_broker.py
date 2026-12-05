"""AWS credential broker."""
import boto3
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from models import Tenant, Session, CredentialMode, SessionPolicyRequest
from utils.exceptions import AuthorizationError
from utils.crypto import generate_secure_token, compute_hash
from .policy_compiler import PolicyCompiler


class CredentialBroker:
    """Broker AWS credentials via AssumeRole."""
    
    def __init__(self):
        self.sts_client = boto3.client('sts')
        self.policy_compiler = PolicyCompiler()
    
    def assume_role(
        self,
        tenant: Tenant,
        policy_request: SessionPolicyRequest,
        source_identity: str,
        session_id: Optional[str] = None,
    ) -> Session:
        """Assume role and create session."""
        if not session_id:
            session_id = generate_secure_token(32)
        
        policy = self.policy_compiler.compile_policy(policy_request)
        policy_hash = self.policy_compiler.compute_policy_hash(policy)
        
        import json
        policy_json = json.dumps(policy)
        
        try:
            response = self.sts_client.assume_role(
                RoleArn=tenant.role_arn,
                RoleSessionName=f"assumebound-{session_id[:20]}",
                DurationSeconds=min(policy_request.ttl, tenant.max_session_duration),
                ExternalId=tenant.external_id,
                Policy=policy_json,
                Tags=[
                    {'Key': 'AssumeBound', 'Value': 'true'},
                    {'Key': 'TenantId', 'Value': tenant.tenant_id},
                    {'Key': 'SessionId', 'Value': session_id[:50]},
                ],
                SourceIdentity=source_identity[:64] if source_identity else None,
            )
        except Exception as e:
            raise AuthorizationError(f"AssumeRole failed: {str(e)}")
        
        credentials_dict = None
        if tenant.credential_mode == CredentialMode.MINT_CREDENTIALS:
            credentials_dict = {
                'AccessKeyId': response['Credentials']['AccessKeyId'],
                'SecretAccessKey': response['Credentials']['SecretAccessKey'],
                'SessionToken': response['Credentials']['SessionToken'],
                'Expiration': response['Credentials']['Expiration'].isoformat(),
            }
        
        session = Session(
            session_id=session_id,
            tenant_id=tenant.tenant_id,
            identity_type='unknown',
            identity_claims={},
            source_identity=source_identity,
            policy_hash=policy_hash,
            created_at=datetime.utcnow(),
            expires_at=response['Credentials']['Expiration'],
            ttl=policy_request.ttl,
            credential_mode=tenant.credential_mode,
            credentials=credentials_dict,
        )
        
        return session
    
    def make_brokered_call(
        self,
        session: Session,
        service: str,
        action: str,
        parameters: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Make a brokered AWS API call using session credentials."""
        if session.credential_mode != CredentialMode.BROKERED_CALL:
            raise AuthorizationError("Session not configured for brokered calls")
        
        if not session.credentials:
            raise AuthorizationError("Session has no credentials")
        
        if datetime.utcnow() > session.expires_at:
            raise AuthorizationError("Session expired")
        
        self._validate_call(service, action, parameters)
        
        try:
            client = boto3.client(
                service,
                aws_access_key_id=session.credentials['AccessKeyId'],
                aws_secret_access_key=session.credentials['SecretAccessKey'],
                aws_session_token=session.credentials['SessionToken'],
            )
            
            method = getattr(client, self._snake_case(action))
            response = method(**parameters)
            
            if 'ResponseMetadata' in response:
                del response['ResponseMetadata']
            
            return response
        
        except Exception as e:
            raise AuthorizationError(f"Brokered call failed: {str(e)}")
    
    def _validate_call(self, service: str, action: str, parameters: Dict[str, Any]) -> None:
        """Validate brokered call parameters."""
        if not service or not action:
            raise AuthorizationError("Service and action required")
        
        if service not in PolicyCompiler.ALLOWED_SERVICES:
            raise AuthorizationError(f"Service not allowed: {service}")
        
        for key, value in parameters.items():
            if isinstance(value, str):
                if '${' in value or '#{' in value:
                    raise AuthorizationError(f"Parameter contains potential injection: {key}")
    
    def _snake_case(self, text: str) -> str:
        """Convert PascalCase to snake_case."""
        import re
        return re.sub(r'(?<!^)(?=[A-Z])', '_', text).lower()
