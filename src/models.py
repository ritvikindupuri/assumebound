"""Data models for AssumeBound."""
from enum import Enum
from typing import Optional, Dict, List, Any
from pydantic import BaseModel, Field, validator
from datetime import datetime


class IdentityType(str, Enum):
    """Types of identity verification."""
    GITHUB_ACTIONS = "github_actions"
    KUBERNETES = "kubernetes"
    SANDBOX_JWT = "sandbox_jwt"
    LAPTOP_AGENT = "laptop_agent"


class CredentialMode(str, Enum):
    """Credential delivery modes."""
    BROKERED_CALL = "brokered_call"
    MINT_CREDENTIALS = "mint_credentials"


class ApprovalStatus(str, Enum):
    """Approval request statuses."""
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"
    USED = "used"


class Tenant(BaseModel):
    """Tenant configuration."""
    tenant_id: str
    name: str
    role_arn: str
    external_id: str
    credential_mode: CredentialMode = CredentialMode.BROKERED_CALL
    allowed_identity_types: List[IdentityType]
    max_session_duration: int = Field(default=3600, ge=900, le=43200)
    require_approval: bool = False
    slack_webhook_url: Optional[str] = None
    free_tier_limit: int = 1000
    created_at: datetime
    updated_at: datetime
    metadata: Dict[str, Any] = Field(default_factory=dict)
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class PolicyAction(BaseModel):
    """Structured policy action."""
    service: str
    actions: List[str]
    
    @validator('actions')
    def validate_actions(cls, v):
        """Ensure actions are valid."""
        for action in v:
            if not action or '*' in action[:-1]:
                raise ValueError(f"Invalid action: {action}")
        return v


class PolicyResource(BaseModel):
    """Structured policy resource."""
    resource_type: str
    arns: List[str]
    
    @validator('arns')
    def validate_arns(cls, v):
        """Validate ARN format and prevent injection."""
        for arn in v:
            if not arn.startswith('arn:aws:'):
                raise ValueError(f"Invalid ARN format: {arn}")
            if '${' in arn or '#{' in arn:
                raise ValueError(f"ARN contains potential injection: {arn}")
        return v


class SessionPolicyRequest(BaseModel):
    """Request for session policy compilation."""
    actions: List[PolicyAction]
    resources: List[PolicyResource]
    ttl: int = Field(default=3600, ge=900, le=43200)
    conditions: Optional[Dict[str, Any]] = None
    
    @validator('ttl')
    def validate_ttl(cls, v):
        """Ensure TTL is within bounds."""
        if v < 900 or v > 43200:
            raise ValueError("TTL must be between 900 and 43200 seconds")
        return v


class AssumeRoleRequest(BaseModel):
    """Request to assume a role."""
    tenant_id: str
    identity_token: str
    policy_request: SessionPolicyRequest
    source_identity: Optional[str] = None
    approval_token: Optional[str] = None


class BrokeredCallRequest(BaseModel):
    """Request for a brokered AWS API call."""
    session_id: str
    service: str
    action: str
    parameters: Dict[str, Any]


class Session(BaseModel):
    """Active session."""
    session_id: str
    tenant_id: str
    identity_type: IdentityType
    identity_claims: Dict[str, Any]
    source_identity: str
    policy_hash: str
    created_at: datetime
    expires_at: datetime
    ttl: int
    credential_mode: CredentialMode
    credentials: Optional[Dict[str, str]] = None
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class AuditLogEntry(BaseModel):
    """Audit log entry with hash chain."""
    log_id: str
    tenant_id: str
    session_id: Optional[str]
    timestamp: datetime
    event_type: str
    identity_type: IdentityType
    source_identity: str
    action: str
    resource: Optional[str]
    result: str
    previous_hash: str
    entry_hash: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class AuditCheckpoint(BaseModel):
    """KMS-signed audit log checkpoint."""
    checkpoint_id: str
    tenant_id: str
    start_log_id: str
    end_log_id: str
    start_timestamp: datetime
    end_timestamp: datetime
    entry_count: int
    final_hash: str
    kms_signature: str
    created_at: datetime
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class ApprovalRequest(BaseModel):
    """Approval request."""
    approval_id: str
    tenant_id: str
    session_id: str
    request_hash: str
    policy_summary: Dict[str, Any]
    status: ApprovalStatus
    created_at: datetime
    expires_at: datetime
    responded_at: Optional[datetime]
    responded_by: Optional[str]
    ttl: int
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class QuotaUsage(BaseModel):
    """Quota usage tracking."""
    tenant_id: str
    period: str
    call_count: int
    last_reset: datetime
    limit: int
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }
