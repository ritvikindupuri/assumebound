"""Laptop agent authentication via GitHub login."""
import jwt
import requests
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from utils.exceptions import AuthenticationError
from utils.crypto import generate_secure_token


class LaptopAuthenticator:
    """Authenticate laptop agents via GitHub OAuth exchange."""
    
    GITHUB_API_BASE = 'https://api.github.com'
    TOKEN_TTL = 300
    
    def __init__(self):
        self._pending_exchanges: Dict[str, Dict[str, Any]] = {}
        self._signing_key: str = generate_secure_token(32)
    
    def initiate_github_login(self, tenant_id: str) -> Dict[str, str]:
        """Initiate GitHub OAuth flow."""
        state_token = generate_secure_token(32)
        
        self._pending_exchanges[state_token] = {
            'tenant_id': tenant_id,
            'created_at': datetime.utcnow(),
            'expires_at': datetime.utcnow() + timedelta(minutes=5),
        }
        
        return {
            'state_token': state_token,
            'auth_url': f'{self.GITHUB_API_BASE}/login/oauth/authorize',
        }
    
    def exchange_github_code(self, state_token: str, github_access_token: str) -> str:
        """Exchange GitHub code for agent token."""
        if state_token not in self._pending_exchanges:
            raise AuthenticationError("Invalid or expired state token")
        
        exchange = self._pending_exchanges.pop(state_token)
        
        if datetime.utcnow() > exchange['expires_at']:
            raise AuthenticationError("State token expired")
        
        try:
            user_resp = requests.get(
                f'{self.GITHUB_API_BASE}/user',
                headers={
                    'Authorization': f'Bearer {github_access_token}',
                    'Accept': 'application/vnd.github.v3+json',
                },
                timeout=5,
            )
            user_resp.raise_for_status()
            user_data = user_resp.json()
            
            username = user_data.get('login')
            user_id = user_data.get('id')
            email = user_data.get('email')
            
            if not username or not user_id:
                raise AuthenticationError("Invalid GitHub user data")
            
            agent_token = self._mint_agent_token(
                tenant_id=exchange['tenant_id'],
                github_username=username,
                github_user_id=user_id,
                email=email,
            )
            
            return agent_token
        
        except requests.RequestException as e:
            raise AuthenticationError(f"GitHub API error: {str(e)}")
    
    def verify_agent_token(self, token: str) -> Dict[str, Any]:
        """Verify laptop agent token."""
        try:
            claims = jwt.decode(
                token,
                self._signing_key,
                algorithms=['HS256'],
                options={
                    'verify_signature': True,
                    'verify_exp': True,
                    'verify_iat': True,
                }
            )
            
            if claims.get('type') != 'laptop_agent':
                raise AuthenticationError("Not a laptop agent token")
            
            if claims.get('exp', 0) < datetime.utcnow().timestamp():
                raise AuthenticationError("Token expired")
            
            return {
                'identity_type': 'laptop_agent',
                'tenant_id': claims.get('tenant_id'),
                'github_username': claims.get('github_username'),
                'github_user_id': claims.get('github_user_id'),
                'email': claims.get('email'),
                'raw_claims': claims,
            }
        
        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"Invalid agent token: {str(e)}")
    
    def _mint_agent_token(self, tenant_id: str, github_username: str, 
                          github_user_id: int, email: Optional[str]) -> str:
        """Mint a short-lived agent token."""
        now = datetime.utcnow()
        expires = now + timedelta(seconds=self.TOKEN_TTL)
        
        claims = {
            'type': 'laptop_agent',
            'tenant_id': tenant_id,
            'github_username': github_username,
            'github_user_id': github_user_id,
            'email': email,
            'iat': int(now.timestamp()),
            'exp': int(expires.timestamp()),
        }
        
        return jwt.encode(claims, self._signing_key, algorithm='HS256')
    
    def cleanup_expired_exchanges(self) -> None:
        """Remove expired exchange tokens."""
        now = datetime.utcnow()
        expired = [
            token for token, data in self._pending_exchanges.items()
            if data['expires_at'] < now
        ]
        for token in expired:
            del self._pending_exchanges[token]
