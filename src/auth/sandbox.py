"""Sandbox JWT verification."""
import boto3
import jwt
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from utils.config import config
from utils.exceptions import AuthenticationError
from utils.time import to_naive_utc


class SandboxVerifier:
    """Verify sandbox JWTs minted for a parent session."""

    MAX_TTL = 3600

    def __init__(self):
        self._trusted_parents: Dict[str, str] = {}
        self._parent_expiry: Dict[str, Optional[datetime]] = {}

    def mint_sandbox_jwt(
        self,
        parent_session_id: str,
        sandbox_id: str,
        ttl: int,
        scopes: Optional[List[str]] = None,
    ) -> str:
        """Mint a sandbox JWT signed with the parent session key."""
        parent = self._load_parent(parent_session_id)
        if not parent or not parent.get('key'):
            raise AuthenticationError(f"Parent session not found: {parent_session_id}")

        expires_at = parent.get('expires_at')
        now = datetime.utcnow()
        if expires_at and now >= expires_at:
            raise AuthenticationError("Parent session expired")

        remaining = int((expires_at - now).total_seconds()) if expires_at else self.MAX_TTL
        if ttl < 1 or ttl > self.MAX_TTL or ttl > remaining:
            raise AuthenticationError("Sandbox TTL exceeds parent session or the 1 hour cap")

        claims = {
            'type': 'sandbox',
            'parent_session_id': parent_session_id,
            'sandbox_id': sandbox_id,
            'max_ttl': ttl,
            'scopes': scopes or [],
            'iat': int(now.timestamp()),
            'exp': int((now + timedelta(seconds=ttl)).timestamp()),
        }
        token = jwt.encode(claims, parent['key'], algorithm='HS256')
        if isinstance(token, bytes):
            return token.decode('utf-8')
        return token

    def verify_sandbox_jwt(self, token: str, parent_session_id: str) -> Dict[str, Any]:
        """Verify a sandbox JWT minted by a parent session."""
        try:
            unverified_claims = jwt.decode(token, options={"verify_signature": False})

            if unverified_claims.get('type') != 'sandbox':
                raise AuthenticationError("Not a sandbox token")

            parent_id = unverified_claims.get('parent_session_id')
            if not parent_id:
                raise AuthenticationError("Missing parent_session_id")

            if parent_id != parent_session_id:
                raise AuthenticationError("Parent session mismatch")

            parent = self._load_parent(parent_id)
            if not parent or not parent.get('key'):
                raise AuthenticationError(f"Parent session not found: {parent_id}")

            if parent.get('expires_at') and datetime.utcnow() >= parent['expires_at']:
                raise AuthenticationError("Parent session expired")

            claims = jwt.decode(
                token,
                parent['key'],
                algorithms=['HS256'],
                options={
                    'verify_signature': True,
                    'verify_exp': True,
                    'verify_iat': True,
                },
            )

            max_ttl = int(claims.get('max_ttl', self.MAX_TTL))
            if max_ttl > self.MAX_TTL:
                raise AuthenticationError("Sandbox TTL exceeds limit")

            if parent.get('expires_at') and int(claims.get('exp', 0)) > int(parent['expires_at'].timestamp()):
                raise AuthenticationError("Sandbox token outlives parent session")

            return {
                'identity_type': 'sandbox_jwt',
                'parent_session_id': parent_id,
                'sandbox_id': claims.get('sandbox_id'),
                'max_ttl': max_ttl,
                'scopes': claims.get('scopes', []),
                'raw_claims': claims,
            }

        except AuthenticationError:
            raise
        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"Invalid sandbox token: {str(e)}")
        except Exception as e:
            raise AuthenticationError(f"Sandbox verification failed: {str(e)}")

    def register_parent_key(
        self,
        session_id: str,
        key: str,
        expires_at: Optional[datetime] = None,
    ) -> None:
        """Register a parent session key in memory. DynamoDB is the durable store."""
        self._trusted_parents[session_id] = key
        self._parent_expiry[session_id] = to_naive_utc(expires_at) if expires_at else None

    def _load_parent(self, parent_session_id: str) -> Optional[Dict[str, Any]]:
        if parent_session_id in self._trusted_parents:
            key = self._trusted_parents.get(parent_session_id) or None
            return {'key': key, 'expires_at': self._parent_expiry.get(parent_session_id)}

        try:
            table = boto3.resource('dynamodb').Table(config.SESSIONS_TABLE)
            item = table.get_item(Key={'session_id': parent_session_id}).get('Item')
        except Exception:
            return None

        if not item:
            return None

        expires_at = None
        if item.get('expires_at'):
            expires_at = to_naive_utc(datetime.fromisoformat(str(item['expires_at'])))
        return {
            'key': item.get('sandbox_signing_key') or None,
            'expires_at': expires_at,
        }
