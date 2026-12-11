"""Identity verification orchestrator."""
from typing import Dict, Any
from models import IdentityType
from utils.exceptions import AuthenticationError
from .oidc import OIDCVerifier
from .sandbox import SandboxVerifier
from .laptop import LaptopAuthenticator


class IdentityVerifier:
    """Orchestrate identity verification across all supported methods."""
    
    def __init__(self):
        self.oidc = OIDCVerifier()
        self.sandbox = SandboxVerifier()
        self.laptop = LaptopAuthenticator()
    
    def verify_identity(self, token: str, identity_type: IdentityType,
                       metadata: Dict[str, Any] = None,
                       registered_issuers: list = None) -> Dict[str, Any]:
        """Verify identity based on type."""
        metadata = metadata or {}
        issuers = list(registered_issuers or [])
        
        if identity_type == IdentityType.GITHUB_ACTIONS:
            return self.oidc.verify_github_actions(token)
        
        elif identity_type == IdentityType.KUBERNETES:
            issuer_url = metadata.get('issuer_url')
            if not issuer_url:
                raise AuthenticationError("Kubernetes verification requires issuer_url")
            return self.oidc.verify_kubernetes(token, issuer_url, issuers)
        
        elif identity_type == IdentityType.SANDBOX_JWT:
            parent_session_id = metadata.get('parent_session_id')
            if not parent_session_id:
                raise AuthenticationError("Sandbox JWT requires parent_session_id")
            return self.sandbox.verify_sandbox_jwt(token, parent_session_id)
        
        elif identity_type == IdentityType.LAPTOP_AGENT:
            return self.laptop.verify_agent_token(token)
        
        else:
            raise AuthenticationError(f"Unsupported identity type: {identity_type}")
    
    def extract_source_identity(self, claims: Dict[str, Any]) -> str:
        """Extract source identity from verified claims."""
        identity_type = claims.get('identity_type')
        
        if identity_type == 'github_actions':
            repo = claims.get('repository', 'unknown')
            actor = claims.get('actor', 'unknown')
            return f"github_actions:{repo}:{actor}"
        
        elif identity_type == 'kubernetes':
            namespace = claims.get('namespace', 'unknown')
            sa = claims.get('service_account', 'unknown')
            return f"kubernetes:{namespace}:{sa}"
        
        elif identity_type == 'sandbox_jwt':
            parent = claims.get('parent_session_id', 'unknown')
            sandbox_id = claims.get('sandbox_id', 'unknown')
            return f"sandbox:{parent}:{sandbox_id}"
        
        elif identity_type == 'laptop_agent':
            username = claims.get('github_username', 'unknown')
            return f"laptop_agent:{username}"
        
        return "unknown"
