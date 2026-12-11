"""AWS credential broker."""
import json
import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, Optional

import boto3

from models import CredentialMode, IdentityType, Session, SessionPolicyRequest, Tenant
from utils.crypto import generate_secure_token
from utils.exceptions import AuthorizationError
from utils.time import to_naive_utc
from .policy_compiler import PolicyCompiler


class CredentialBroker:
    """Broker AWS credentials via AssumeRole."""

    def __init__(self):
        self.policy_compiler = PolicyCompiler()

    def _sts(self):
        return boto3.client('sts')

    def assume_role(
        self,
        tenant: Tenant,
        policy_request: SessionPolicyRequest,
        source_identity: str,
        identity_type: IdentityType = IdentityType.GITHUB_ACTIONS,
        identity_claims: Optional[Dict[str, Any]] = None,
        session_id: Optional[str] = None,
    ) -> Session:
        """Assume role and create a session.

        Credentials are always kept on the session so brokered calls can use
        them. Callers decide whether to hand those credentials to the agent.
        """
        if not session_id:
            session_id = generate_secure_token(32)

        policy = self.policy_compiler.compile_policy(policy_request)
        policy_hash = self.policy_compiler.compute_policy_hash(policy)
        policy_json = json.dumps(policy)

        duration = int(min(policy_request.ttl, tenant.max_session_duration))
        duration = max(900, min(duration, 43200))
        role_session_name = re.sub(
            r'[^\w+=,.@-]',
            '_',
            f"assumebound-{session_id}",
        )[:64]

        kwargs: Dict[str, Any] = {
            'RoleArn': tenant.role_arn,
            'RoleSessionName': role_session_name,
            'DurationSeconds': duration,
            'Policy': policy_json,
            'Tags': [
                {'Key': 'AssumeBound', 'Value': 'true'},
                {'Key': 'TenantId', 'Value': tenant.tenant_id[:256]},
                {'Key': 'SessionId', 'Value': session_id[:256]},
            ],
        }
        if tenant.external_id:
            kwargs['ExternalId'] = tenant.external_id
        if source_identity:
            kwargs['SourceIdentity'] = self._sts_source_identity(source_identity)

        try:
            response = self._sts().assume_role(**kwargs)
        except Exception as e:
            raise AuthorizationError(f"AssumeRole failed: {str(e)}")

        expires_at = self._expiration(response['Credentials']['Expiration'])
        credentials = {
            'AccessKeyId': response['Credentials']['AccessKeyId'],
            'SecretAccessKey': response['Credentials']['SecretAccessKey'],
            'SessionToken': response['Credentials']['SessionToken'],
            'Expiration': expires_at.isoformat(),
        }

        return Session(
            session_id=session_id,
            tenant_id=tenant.tenant_id,
            identity_type=identity_type,
            identity_claims=identity_claims or {},
            source_identity=source_identity,
            policy_hash=policy_hash,
            created_at=datetime.utcnow(),
            expires_at=expires_at,
            ttl=policy_request.ttl,
            credential_mode=tenant.credential_mode,
            credentials=credentials,
            policy=policy,
            sandbox_signing_key=generate_secure_token(32),
        )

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

        if datetime.utcnow() > to_naive_utc(session.expires_at):
            raise AuthorizationError("Session expired")

        self._validate_call(session, service, action, parameters)

        try:
            client = boto3.client(
                service,
                aws_access_key_id=session.credentials['AccessKeyId'],
                aws_secret_access_key=session.credentials['SecretAccessKey'],
                aws_session_token=session.credentials['SessionToken'],
            )

            method = getattr(client, self._snake_case(action))
            response = method(**parameters)

            if isinstance(response, dict) and 'ResponseMetadata' in response:
                del response['ResponseMetadata']

            return self._to_jsonable(response)

        except AuthorizationError:
            raise
        except Exception as e:
            raise AuthorizationError(f"Brokered call failed: {str(e)}")

    def _validate_call(
        self,
        session: Session,
        service: str,
        action: str,
        parameters: Dict[str, Any],
    ) -> None:
        """Validate brokered call parameters against the session policy."""
        if not service or not action:
            raise AuthorizationError("Service and action required")

        if service not in PolicyCompiler.ALLOWED_SERVICES:
            raise AuthorizationError(f"Service not allowed: {service}")

        if session.policy is not None and not self._policy_allows(session.policy, service, action):
            raise AuthorizationError(f"Action not allowed by session policy: {service}:{action}")

        for key, value in parameters.items():
            if isinstance(value, str):
                if '${' in value or '#{' in value:
                    raise AuthorizationError(f"Parameter contains potential injection: {key}")

    def _policy_allows(self, policy: Dict[str, Any], service: str, action: str) -> bool:
        wanted = self._canonical_action(service, action)
        for statement in policy.get('Statement', []):
            if statement.get('Effect') != 'Allow':
                continue
            actions = statement.get('Action', [])
            if isinstance(actions, str):
                actions = [actions]
            for candidate in actions:
                if ':' in candidate:
                    svc, act = candidate.split(':', 1)
                else:
                    svc, act = service, candidate
                if svc.lower() == service.lower() and act == '*':
                    return True
                if self._canonical_action(svc, act) == wanted:
                    return True
        return False

    def _canonical_action(self, service: str, action: str) -> str:
        """Compare PutObject and put_object as the same API operation."""
        return f"{service}:{action.replace('_', '')}".lower()

    def _snake_case(self, text: str) -> str:
        """Convert PascalCase to snake_case. Leave snake_case unchanged."""
        if '_' in text and text.lower() == text:
            return text
        return re.sub(r'(?<!^)(?=[A-Z])', '_', text).lower()

    def _sts_source_identity(self, source_identity: str) -> str:
        """STS SourceIdentity only allows a limited character set."""
        cleaned = re.sub(r'[^\w+=,.@-]', '_', source_identity)[:64]
        if len(cleaned) < 2:
            cleaned = 'ab_agent'
        return cleaned

    def _expiration(self, expiration: Any) -> datetime:
        if isinstance(expiration, datetime):
            return to_naive_utc(expiration)
        if isinstance(expiration, str):
            text = expiration.replace('Z', '+00:00')
            return to_naive_utc(datetime.fromisoformat(text))
        return datetime.utcfromtimestamp(float(expiration))

    def _to_jsonable(self, value: Any) -> Any:
        if isinstance(value, datetime):
            return to_naive_utc(value).isoformat()
        if isinstance(value, Decimal):
            if value == value.to_integral_value():
                return int(value)
            return float(value)
        if isinstance(value, bytes):
            return value.decode('utf-8', errors='replace')
        if isinstance(value, dict):
            return {str(key): self._to_jsonable(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._to_jsonable(item) for item in value]
        if hasattr(value, 'read') and callable(value.read):
            data = value.read()
            if isinstance(data, bytes):
                return data.decode('utf-8', errors='replace')
            return data
        return value
