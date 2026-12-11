"""Laptop agent authentication via GitHub login."""
import boto3
import jwt
import requests
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from utils.config import config
from utils.crypto import generate_secure_token
from utils.exceptions import AuthenticationError
from utils.time import epoch_seconds, to_naive_utc


class LaptopAuthenticator:
    """Authenticate laptop agents via GitHub OAuth exchange."""

    GITHUB_API_BASE = 'https://api.github.com'
    TOKEN_TTL = 300

    def _signing_key(self) -> str:
        key = config.LAPTOP_SIGNING_KEY
        if not key:
            raise AuthenticationError("LAPTOP_SIGNING_KEY is not configured")
        return key

    def _table(self):
        return boto3.resource('dynamodb').Table(config.LAPTOP_EXCHANGES_TABLE)

    def initiate_github_login(self, tenant_id: str) -> Dict[str, str]:
        """Start a GitHub login and persist the state token."""
        state_token = generate_secure_token(32)
        now = datetime.utcnow()
        expires_at = now + timedelta(minutes=5)

        try:
            self._table().put_item(Item={
                'state_token': state_token,
                'tenant_id': tenant_id,
                'created_at': now.isoformat(),
                'expires_at': expires_at.isoformat(),
                'ttl': epoch_seconds(expires_at),
            })
        except AuthenticationError:
            raise
        except Exception as e:
            raise AuthenticationError(f"Could not start laptop login: {e}")

        return {
            'state_token': state_token,
            'auth_url': f'{self.GITHUB_API_BASE}/login/oauth/authorize?state={state_token}',
        }

    def exchange_github_code(self, state_token: str, github_access_token: str) -> str:
        """Exchange a GitHub access token for a short-lived agent token."""
        exchange = self._pop_exchange(state_token)
        if not exchange:
            raise AuthenticationError("Invalid or expired state token")

        expires_at = to_naive_utc(datetime.fromisoformat(exchange['expires_at']))
        if datetime.utcnow() > expires_at:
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
        except requests.RequestException as e:
            raise AuthenticationError(f"GitHub API error: {str(e)}")

        username = user_data.get('login')
        user_id = user_data.get('id')
        email = user_data.get('email')
        if not username or not user_id:
            raise AuthenticationError("Invalid GitHub user data")

        return self._mint_agent_token(
            tenant_id=exchange['tenant_id'],
            github_username=username,
            github_user_id=user_id,
            email=email,
        )

    def verify_agent_token(self, token: str) -> Dict[str, Any]:
        """Verify laptop agent token."""
        try:
            claims = jwt.decode(
                token,
                self._signing_key(),
                algorithms=['HS256'],
                options={
                    'verify_signature': True,
                    'verify_exp': True,
                    'verify_iat': True,
                },
            )

            if claims.get('type') != 'laptop_agent':
                raise AuthenticationError("Not a laptop agent token")

            return {
                'identity_type': 'laptop_agent',
                'tenant_id': claims.get('tenant_id'),
                'github_username': claims.get('github_username'),
                'github_user_id': claims.get('github_user_id'),
                'email': claims.get('email'),
                'raw_claims': claims,
            }

        except AuthenticationError:
            raise
        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"Invalid agent token: {str(e)}")

    def _mint_agent_token(
        self,
        tenant_id: str,
        github_username: str,
        github_user_id: int,
        email: Optional[str],
    ) -> str:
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
        token = jwt.encode(claims, self._signing_key(), algorithm='HS256')
        if isinstance(token, bytes):
            return token.decode('utf-8')
        return token

    def _pop_exchange(self, state_token: str) -> Optional[Dict[str, Any]]:
        try:
            table = self._table()
            item = table.get_item(Key={'state_token': state_token}).get('Item')
            if not item:
                return None
            table.delete_item(Key={'state_token': state_token})
            return item
        except Exception as e:
            raise AuthenticationError(f"Could not read laptop login state: {e}")

    def cleanup_expired_exchanges(self) -> None:
        """Delete expired login state."""
        try:
            table = self._table()
            response = table.scan()
        except Exception:
            return

        now = datetime.utcnow()
        for item in response.get('Items', []):
            expires_at = item.get('expires_at')
            if not expires_at:
                continue
            if now > to_naive_utc(datetime.fromisoformat(expires_at)):
                table.delete_item(Key={'state_token': item['state_token']})
