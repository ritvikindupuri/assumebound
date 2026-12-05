"""Configuration management."""
import os
from typing import Optional


class Config:
    """Application configuration."""
    
    TENANTS_TABLE: str = os.environ.get('TENANTS_TABLE', 'assumebound-tenants')
    SESSIONS_TABLE: str = os.environ.get('SESSIONS_TABLE', 'assumebound-sessions')
    AUDIT_LOG_TABLE: str = os.environ.get('AUDIT_LOG_TABLE', 'assumebound-audit-log')
    APPROVALS_TABLE: str = os.environ.get('APPROVALS_TABLE', 'assumebound-approvals')
    QUOTAS_TABLE: str = os.environ.get('QUOTAS_TABLE', 'assumebound-quotas')
    AUDIT_BUCKET: str = os.environ.get('AUDIT_BUCKET', '')
    KMS_KEY_ID: str = os.environ.get('KMS_KEY_ID', '')
    LOG_LEVEL: str = os.environ.get('LOG_LEVEL', 'INFO')
    
    # Security settings
    MAX_POLICY_SIZE: int = 2048
    MAX_SESSION_DURATION: int = 43200
    MIN_SESSION_DURATION: int = 900
    MAX_APPROVAL_AGE: int = 300
    
    # Rate limiting
    RATE_LIMIT_WINDOW: int = 60
    RATE_LIMIT_MAX_REQUESTS: int = 100
    
    # OIDC settings
    OIDC_TIMEOUT: int = 5
    OIDC_MAX_RETRIES: int = 3
    
    @classmethod
    def validate(cls) -> None:
        """Validate required configuration."""
        required = ['KMS_KEY_ID', 'AUDIT_BUCKET']
        missing = [key for key in required if not getattr(cls, key)]
        if missing:
            raise ValueError(f"Missing required config: {', '.join(missing)}")


config = Config()
