# Security Architecture

## Threat Model

AssumeBound defends against:

1. **Credential theft**: Agents never see credentials in brokered mode
2. **Policy injection**: All ARNs and actions validated and sanitized
3. **Privilege escalation**: Session policies compiled from structured requests
4. **SSRF attacks**: OIDC discovery validates URLs and blocks private IPs
5. **Replay attacks**: Approvals are single-use and hash-bound
6. **Audit tampering**: Hash-chained log with KMS-signed checkpoints

## Identity Verification

### GitHub Actions OIDC

- Verifies JWT signature against GitHub's JWKS
- Validates issuer is `https://token.actions.githubusercontent.com`
- Extracts repository, workflow, actor, and run ID
- Embeds source identity in AWS session tags

**Security properties:**
- GitHub signs tokens; cannot be forged
- Short-lived (5 minutes)
- Tied to specific workflow run

### Kubernetes Service Accounts

- Verifies JWT against registered issuer's JWKS
- Requires explicit issuer registration per tenant
- Validates namespace and service account claims
- SSRF protection: only HTTPS issuers, blocks private IPs

**Security properties:**
- K8s cluster must be explicitly registered
- Tokens bound to service account
- Namespace isolation

### Sandbox JWTs

- Minted by parent session using ephemeral key
- Parent session ID embedded in token
- TTL capped at parent's remaining time
- Cannot outlive parent

**Security properties:**
- Delegation chain tracked in audit log
- Parent can limit sandbox scopes
- Sandbox revoked when parent expires

### Laptop Agents

- GitHub OAuth exchange
- Short-lived agent token (5 minutes)
- GitHub username embedded in source identity

**Security properties:**
- User must authenticate with GitHub
- Cannot be automated (requires human login)
- Limited TTL forces re-authentication

## Policy Compilation

### Structured Requests

Agents send:
```json
{
  "actions": [{"service": "s3", "actions": ["GetObject"]}],
  "resources": [{"resource_type": "bucket", "arns": ["arn:aws:s3:::bucket/*"]}],
  "ttl": 3600
}
```

AssumeBound compiles to IAM policy with:
- Service allowlist (s3, dynamodb, ec2, etc.)
- Action format validation
- ARN sanitization
- Wildcard safety checks
- Injection guards

### Injection Prevention

**ARN injection:**
```
arn:aws:s3:::${INJECTION}  → REJECTED
arn:aws:s3:::#{INJECTION}  → REJECTED
```

**Action wildcard:**
```
s3:*GetObject  → REJECTED (wildcard mid-string)
s3:*           → ALLOWED (trailing wildcard)
```

**Unsafe wildcards:**
```
arn:aws:s3:::*  → REJECTED (global wildcard)
arn:aws:s3:::bucket/*  → ALLOWED (prefix wildcard)
```

## Brokered Calls

Default mode: agents call AssumeBound API, which proxies to AWS.

**Flow:**
1. Agent: "Get s3://bucket/file.txt"
2. AssumeBound validates session
3. AssumeBound validates action is in session policy
4. AssumeBound calls AWS with session credentials
5. AssumeBound returns result to agent

**Benefits:**
- Credentials never leave AssumeBound
- API calls logged per-action
- Can inject additional constraints (e.g., MFA)
- Can block calls in real-time

**Tradeoffs:**
- Higher latency (extra hop)
- AssumeBound must support service API shapes

## Credential Mint Mode

Optional mode: AssumeBound returns temporary credentials to agent.

**Use when:**
- Agent needs high throughput (avoid proxy hop)
- Agent uses SDK features AssumeBound doesn't support
- Agent runs in isolated environment

**Security:**
- Credentials are short-lived (15 min - 12 hours)
- Session policy bounds what credentials can do
- Audit log captures credential mint
- Agent activity logged in CloudTrail

**Enable per-tenant:**
```json
{
  "credential_mode": "mint_credentials"
}
```

## Approval Workflow

### Hash Binding

Approval token bound to request hash:

1. Agent requests access with policy
2. AssumeBound computes `policy_hash = SHA256(policy)`
3. Approval stored: `{approval_id, policy_hash, ...}`
4. Slack notification sent with approval_id and hash
5. Approver clicks "Approve"
6. Agent retries with `approval_token = approval_id`
7. AssumeBound validates:
   - Approval exists
   - Status is APPROVED
   - Request hash matches
   - Not expired (5 minutes)
   - Not already used

**Prevents:**
- Approval reuse: single-use tokens
- Policy swap: hash must match
- Stale approvals: 5-minute expiry

### Slack Integration

AssumeBound posts approval requests to Slack webhook:

```json
{
  "text": "🔐 AssumeBound Approval Request",
  "blocks": [
    {
      "type": "section",
      "fields": [
        {"type": "mrkdwn", "text": "*Tenant:* customer-name"},
        {"type": "mrkdwn", "text": "*Actions:* 2 action(s)"},
        {"type": "mrkdwn", "text": "*Approval ID:* abc123"}
      ]
    }
  ]
}
```

Approver uses CLI or API:
```bash
assumebound approve --approval-id abc123 --approver admin@example.com
```

## Audit Log

### Hash Chain

Each entry includes:
- Previous entry's hash
- Current entry data (tenant, action, timestamp, etc.)
- Chain hash: `SHA256(previous_hash || entry_hash)`

**Genesis:** First entry has `previous_hash = "0" * 64`

**Verification:**
```python
for i, entry in enumerate(entries):
    expected_prev = entries[i-1].entry_hash if i > 0 else GENESIS
    assert entry.previous_hash == expected_prev
    assert entry.entry_hash == SHA256(previous_hash || entry_data)
```

**Properties:**
- Cannot delete entry without breaking chain
- Cannot reorder entries
- Cannot modify entry without recalculating hash

### KMS-Signed Checkpoints

Every 100 entries, AssumeBound creates checkpoint:

```json
{
  "checkpoint_id": "...",
  "tenant_id": "...",
  "entry_count": 100,
  "final_hash": "...",
  "kms_signature": "..."
}
```

Signature: `KMS.Sign(checkpoint_data, RSASSA_PKCS1_V1_5_SHA_256)`

Stored in S3 with KMS encryption.

**Verification (offline):**
1. Export audit log from DynamoDB
2. Download checkpoint from S3
3. Verify chain integrity
4. Verify checkpoint signature with KMS public key

**Properties:**
- Checkpoint proves log state at time T
- KMS signature proves AssumeBound created checkpoint
- Cannot forge checkpoint (need KMS key)

### Offline Verifier

```python
from src.audit.verifier import AuditLogVerifier

verifier = AuditLogVerifier()

# Verify exported log
with open('export.json') as f:
    export = json.load(f)

result = verifier.verify_export(export)
print(result)  # {'valid': True, 'entry_count': 500, 'errors': []}

# Verify checkpoint
with open('checkpoint.json') as f:
    checkpoint = json.load(f)

with open('kms-public-key.pem', 'rb') as f:
    public_key = f.read()

valid = verifier.verify_checkpoint(checkpoint, public_key)
print(valid)  # True
```

## Quotas

Per-tenant monthly limits prevent abuse:

```json
{
  "tenant_id": "customer-name",
  "period": "2024-01",
  "call_count": 150,
  "limit": 1000
}
```

Counter incremented on:
- AssumeRole calls
- Brokered API calls

**Not counted:**
- Health checks
- Quota checks
- Approval responses

**Enforcement:**
- Checked before AssumeRole
- Resets monthly (YYYY-MM)

## Rate Limiting

Per-tenant rate limits:

- 100 requests per minute (default)
- Configurable per tenant
- Sliding window

**Implementation:**
- DynamoDB atomic counters
- TTL cleanup

## Fail-Closed

AssumeBound fails closed on errors:

- OIDC verification fails → 401 Unauthorized
- Policy compilation fails → 400 Bad Request
- AssumeRole fails → 403 Forbidden
- Quota exceeded → 429 Too Many Requests
- Approval required → 200 with `status: approval_required`

**Never returns partial credentials or allows unauthorized access.**

## Tenant Isolation

Each tenant has:
- Unique external ID (32+ bytes)
- Separate role in customer account
- Isolated quota counters
- Separate audit log chain

Cross-tenant access impossible:
- Session IDs include tenant ID
- All queries filtered by tenant_id
- DynamoDB LSI on tenant_id

## Monitoring

### CloudWatch Metrics

- AssumeRole success/failure rate
- Brokered call latency
- Quota usage
- Approval request rate

### CloudWatch Alarms

- AssumeRole failure rate > 10%
- Quota > 90% of limit
- Approval request spike

### CloudTrail

All STS AssumeRole calls logged:
- Role ARN
- External ID
- Source identity
- Session tags
- Assumed role ARN

## Incident Response

### Compromised Session

1. Identify session ID from audit log
2. Session expires automatically (TTL)
3. Review audit log for unauthorized actions
4. Rotate external ID if needed
5. Revoke approval if granted

### Compromised External ID

1. Generate new external ID
2. Update tenant configuration
3. Update customer role trust policy
4. Old external ID immediately invalid

### Compromised OIDC Token

- GitHub tokens expire in 5 minutes
- K8s tokens expire per cluster policy
- Sandbox tokens bound to parent TTL
- Laptop agent tokens expire in 5 minutes

**No persistent credentials to rotate.**

## Compliance

### SOC 2 Type II

- Audit log provides evidence
- Access controls documented
- Incident response procedures
- Availability monitoring

### ISO 27001

- Risk assessment: threat model
- Access control: identity verification
- Cryptography: KMS signing
- Logging: immutable audit trail

### HIPAA

- Audit trails: required
- Access controls: required
- Encryption: at rest (KMS) and in transit (TLS)
- Minimum necessary: session policies

## Best Practices

1. **Enable brokered mode**: Default, most secure
2. **Require approvals**: For production accounts
3. **Short TTLs**: 15-30 minutes for agents
4. **Monitor quotas**: Alert at 80%
5. **Review audit logs**: Weekly exports
6. **Verify chains**: Monthly offline verification
7. **Rotate external IDs**: Every 90 days
8. **Register K8s issuers**: One per cluster
9. **Restrict Slack webhooks**: Private channels
10. **Enable CloudTrail**: Track all AssumeRole
