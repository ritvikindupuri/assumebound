"""OIDC identity verification."""
import requests
import jwt
from typing import Dict, Any, Optional
from urllib.parse import urlparse
from datetime import datetime, timedelta
from utils.exceptions import OIDCError, AuthenticationError
from utils.config import config


class OIDCVerifier:
    """OIDC token verifier with SSRF protection."""
    
    ALLOWED_ISSUERS = {
        'https://token.actions.githubusercontent.com',
    }
    
    ALLOWED_DOMAINS = {
        'token.actions.githubusercontent.com',
        'github.com',
    }
    
    def __init__(self):
        self._jwks_cache: Dict[str, Dict[str, Any]] = {}
        self._cache_expiry: Dict[str, datetime] = {}
    
    def verify_github_actions(self, token: str) -> Dict[str, Any]:
        """Verify GitHub Actions OIDC token."""
        try:
            unverified_header = jwt.get_unverified_header(token)
            unverified_claims = jwt.decode(token, options={"verify_signature": False})
            
            issuer = unverified_claims.get('iss')
            if issuer != 'https://token.actions.githubusercontent.com':
                raise OIDCError(f"Invalid issuer: {issuer}")
            
            jwks = self._get_jwks(issuer)
            
            kid = unverified_header.get('kid')
            if not kid:
                raise OIDCError("Missing kid in token header")
            
            signing_key = None
            for key in jwks.get('keys', []):
                if key.get('kid') == kid:
                    signing_key = jwt.algorithms.RSAAlgorithm.from_jwk(key)
                    break
            
            if not signing_key:
                raise OIDCError(f"Signing key not found: {kid}")
            
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=['RS256'],
                options={
                    'verify_signature': True,
                    'verify_exp': True,
                    'verify_iat': True,
                    'verify_aud': False,
                }
            )
            
            if claims.get('exp', 0) < datetime.utcnow().timestamp():
                raise OIDCError("Token expired")
            
            return {
                'identity_type': 'github_actions',
                'repository': claims.get('repository'),
                'workflow': claims.get('workflow'),
                'actor': claims.get('actor'),
                'ref': claims.get('ref'),
                'sha': claims.get('sha'),
                'run_id': claims.get('run_id'),
                'job_workflow_ref': claims.get('job_workflow_ref'),
                'raw_claims': claims,
            }
        
        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"Invalid token: {str(e)}")
        except Exception as e:
            raise AuthenticationError(f"Token verification failed: {str(e)}")
    
    def verify_kubernetes(self, token: str, issuer_url: str) -> Dict[str, Any]:
        """Verify Kubernetes service account token."""
        if not self._is_safe_issuer(issuer_url):
            raise OIDCError(f"Issuer not registered: {issuer_url}")
        
        try:
            unverified_header = jwt.get_unverified_header(token)
            unverified_claims = jwt.decode(token, options={"verify_signature": False})
            
            if unverified_claims.get('iss') != issuer_url:
                raise OIDCError("Issuer mismatch")
            
            jwks = self._get_jwks(issuer_url)
            
            kid = unverified_header.get('kid')
            signing_key = None
            for key in jwks.get('keys', []):
                if key.get('kid') == kid:
                    signing_key = jwt.algorithms.RSAAlgorithm.from_jwk(key)
                    break
            
            if not signing_key:
                raise OIDCError(f"Signing key not found: {kid}")
            
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=['RS256'],
                options={
                    'verify_signature': True,
                    'verify_exp': True,
                    'verify_iat': True,
                    'verify_aud': False,
                }
            )
            
            namespace = claims.get('kubernetes.io', {}).get('namespace')
            service_account = claims.get('kubernetes.io', {}).get('serviceaccount', {}).get('name')
            
            return {
                'identity_type': 'kubernetes',
                'issuer': issuer_url,
                'namespace': namespace,
                'service_account': service_account,
                'subject': claims.get('sub'),
                'raw_claims': claims,
            }
        
        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"Invalid token: {str(e)}")
        except Exception as e:
            raise AuthenticationError(f"Token verification failed: {str(e)}")
    
    def _get_jwks(self, issuer: str) -> Dict[str, Any]:
        """Fetch JWKS with caching and SSRF protection."""
        now = datetime.utcnow()
        
        if issuer in self._jwks_cache:
            if issuer in self._cache_expiry and self._cache_expiry[issuer] > now:
                return self._jwks_cache[issuer]
        
        if not self._is_safe_issuer(issuer):
            raise OIDCError(f"Unsafe issuer URL: {issuer}")
        
        well_known_url = f"{issuer}/.well-known/openid-configuration"
        
        try:
            config_resp = requests.get(
                well_known_url,
                timeout=config.OIDC_TIMEOUT,
                allow_redirects=False,
            )
            config_resp.raise_for_status()
            oidc_config = config_resp.json()
            
            jwks_uri = oidc_config.get('jwks_uri')
            if not jwks_uri:
                raise OIDCError("No jwks_uri in OIDC config")
            
            if not self._is_safe_url(jwks_uri):
                raise OIDCError(f"Unsafe JWKS URI: {jwks_uri}")
            
            jwks_resp = requests.get(
                jwks_uri,
                timeout=config.OIDC_TIMEOUT,
                allow_redirects=False,
            )
            jwks_resp.raise_for_status()
            jwks = jwks_resp.json()
            
            self._jwks_cache[issuer] = jwks
            self._cache_expiry[issuer] = now + timedelta(hours=1)
            
            return jwks
        
        except requests.RequestException as e:
            raise OIDCError(f"Failed to fetch JWKS: {str(e)}")
    
    def _is_safe_issuer(self, issuer: str) -> bool:
        """Check if issuer is in allowed list or registered."""
        if issuer in self.ALLOWED_ISSUERS:
            return True
        
        return self._is_registered_issuer(issuer)
    
    def _is_registered_issuer(self, issuer: str) -> bool:
        """Check if issuer is registered in tenant config."""
        return False
    
    def _is_safe_url(self, url: str) -> bool:
        """Validate URL to prevent SSRF."""
        try:
            parsed = urlparse(url)
            
            if parsed.scheme not in ('https',):
                return False
            
            if not parsed.netloc:
                return False
            
            hostname = parsed.hostname
            if not hostname:
                return False
            
            if hostname in ('localhost', '127.0.0.1', '0.0.0.0'):
                return False
            
            if hostname.startswith('169.254.'):
                return False
            
            if hostname.startswith('10.') or hostname.startswith('192.168.'):
                return False
            
            if hostname.startswith('172.'):
                second_octet = int(hostname.split('.')[1])
                if 16 <= second_octet <= 31:
                    return False
            
            if parsed.netloc in self.ALLOWED_DOMAINS:
                return True
            
            return False
        
        except Exception:
            return False
