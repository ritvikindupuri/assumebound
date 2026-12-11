"""Configuration management."""
import os


class Config:
    """Application configuration.

    Environment-backed values are read on access so tests can set them
    after import and so Lambda cold starts see the current environment.
    """

    MAX_POLICY_SIZE: int = 2048
    MAX_SESSION_DURATION: int = 43200
    MIN_SESSION_DURATION: int = 900
    MAX_APPROVAL_AGE: int = 300

    RATE_LIMIT_WINDOW: int = 60
    RATE_LIMIT_MAX_REQUESTS: int = 100

    OIDC_TIMEOUT: int = 5
    OIDC_MAX_RETRIES: int = 3

    @property
    def TENANTS_TABLE(self) -> str:
        return os.environ.get('TENANTS_TABLE', 'assumebound-tenants')

    @property
    def SESSIONS_TABLE(self) -> str:
        return os.environ.get('SESSIONS_TABLE', 'assumebound-sessions')

    @property
    def AUDIT_LOG_TABLE(self) -> str:
        return os.environ.get('AUDIT_LOG_TABLE', 'assumebound-audit-log')

    @property
    def APPROVALS_TABLE(self) -> str:
        return os.environ.get('APPROVALS_TABLE', 'assumebound-approvals')

    @property
    def LAPTOP_EXCHANGES_TABLE(self) -> str:
        return os.environ.get('LAPTOP_EXCHANGES_TABLE', 'assumebound-laptop-exchanges')

    @property
    def AUDIT_BUCKET(self) -> str:
        return os.environ.get('AUDIT_BUCKET', '')

    @property
    def KMS_KEY_ID(self) -> str:
        """Asymmetric KMS key used to sign audit checkpoints."""
        return os.environ.get('KMS_KEY_ID', '')

    @property
    def S3_KMS_KEY_ID(self) -> str:
        """Symmetric KMS key used to encrypt audit objects in S3."""
        return os.environ.get('S3_KMS_KEY_ID', '')

    @property
    def LAPTOP_SIGNING_KEY(self) -> str:
        return os.environ.get('LAPTOP_SIGNING_KEY', '')

    @property
    def LOG_LEVEL(self) -> str:
        return os.environ.get('LOG_LEVEL', 'INFO')

    def validate(self) -> None:
        """Validate required configuration."""
        required = ['KMS_KEY_ID', 'AUDIT_BUCKET', 'S3_KMS_KEY_ID', 'LAPTOP_SIGNING_KEY']
        missing = [key for key in required if not getattr(self, key)]
        if missing:
            raise ValueError(f"Missing required config: {', '.join(missing)}")


config = Config()
