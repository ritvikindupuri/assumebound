"""Sandbox JWT verification."""
import jwt
from typing import Dict, Any
from datetime import datetime
from utils.exceptions import AuthenticationError


class SandboxVerifier:
    """Verify sandbox JWTs minted by parent identities."""
    
    def __init__(self):
        self._trusted_parents: Dict[str, str] = {}
    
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
            
            parent_key = self._get_parent_key(parent_id)
            if not parent_key:
                raise AuthenticationError(f"Parent session not found: {parent_id}")
            
            claims = jwt.decode(
                token,
                parent_key,
                algorithms=['HS256'],
                options={
                    'verify_signature': True,
                    'verify_exp': True,
                    'verify_iat': True,
                }
            )
            
            if claims.get('exp', 0) < datetime.utcnow().timestamp():
                raise AuthenticationError("Sandbox token expired")
            
            max_ttl = claims.get('max_ttl', 3600)
            if max_ttl > 3600:
                raise AuthenticationError("Sandbox TTL exceeds limit")
            
            return {
                'identity_type': 'sandbox_jwt',
                'parent_session_id': parent_id,
                'sandbox_id': claims.get('sandbox_id'),
                'max_ttl': max_ttl,
                'scopes': claims.get('scopes', []),
                'raw_claims': claims,
            }
        
        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"Invalid sandbox token: {str(e)}")
        except Exception as e:
            raise AuthenticationError(f"Sandbox verification failed: {str(e)}")
    
    def _get_parent_key(self, parent_session_id: str) -> str:
        """Get signing key for parent session."""
        return self._trusted_parents.get(parent_session_id, '')
    
    def register_parent_key(self, session_id: str, key: str) -> None:
        """Register a parent session's signing key."""
        self._trusted_parents[session_id] = key
