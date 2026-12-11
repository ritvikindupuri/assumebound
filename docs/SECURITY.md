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
- Reads repository, workflow, actor, and run ID when GitHub includes those claims
- Sends the verified identity as STS `SourceIdentity` (sanitized to the STS character set, at most 64 characters)
- Session tags are `AssumeBound`, `TenantId`, and `SessionId`

**Security properties:**
- GitHub signs the token
- The broker rejects a token whose `exp` has passed
- A client-supplied `source_identity` is ignored

### Kubernetes Service Accounts

- Verifies the JWT against the issuer's JWKS
- The issuer must be listed on the tenant as `oidc_issuers` or `identity_issuers`
- Records namespace and service account when `kubernetes.io` claims are present
- SSRF protection: HTTPS only. Localhost, link-local, and private addresses are rejected, including a registered `https://127.0.0.1` issuer

**Security properties:**
- An unregistered issuer is rejected
- The JWKS host must match the registered issuer host or the built-in allowlist

### Sandbox JWTs

- `POST /v1/sandbox/tokens` mints an HMAC JWT from a parent session
- The signing key is stored on the parent session and is not returned
- TTL cannot exceed 3600 seconds or the parent's remaining life
- The child issuance still sends its own session policy; the broker caps that policy's TTL with the token's `max_ttl`

**Security properties:**
- The child token does not outlive the parent
- Scopes supplied at mint time are stored on the token. They are not a second policy compiler

### Laptop Agents

- `POST /v1/auth/laptop/start` stores a state token in DynamoDB
- `POST /v1/auth/laptop/exchange` calls the GitHub user API with the supplied access token
- The broker signs a 5-minute HMAC JWT with the stack parameter `LaptopSigningKey`
- Source identity is `laptop_agent:<github login>`

**Security properties:**
- The signing key is the deployed secret, not a value generated per process
- The token expires after 300 seconds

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
- The HTTP response omits the STS keys. They stay on the session row
- Each call is written to the audit log
- An action outside the stored session policy is rejected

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

When `require_approval` is true, issuance returns `approval_required` and does not call STS yet. The stored `request_hash` is the SHA-256 of the canonical compiled IAM policy (`sort_keys=True`, compact separators), not a hash of the raw request body.

The approver must prove a different identity:

1. The approve and deny routes require `identity_token` and `identity_type`.
2. That token is verified with the same identity verifiers used for issuance.
3. The resulting source identity must be listed on `tenant.approvers`.
4. It must not equal `requested_by`. The requesting agent cannot approve its own request.
5. An empty `approvers` list, a missing actor, or the identity `unknown` is rejected.

A later issuance sends `approval_token` set to the approval id. `check_approval` accepts it only when the status is `approved`, the row is unexpired (300 seconds), and the compiled policy hash matches. A match marks the approval `used`. A different policy is a hash mismatch and does not consume the approval.

```bash
./cli/assumebound --api-url "$API_URL" approve \
  --approval-id "$APPROVAL_ID" \
  --token "$APPROVER_TOKEN" \
  --identity-type laptop_agent
```

The HTTP body is the same pair of fields:

```json
{"identity_token": "<approver token>", "identity_type": "laptop_agent"}
```

A successful response includes `responded_by` set to the verified source identity, for example `laptop_agent:secadmin`.

### Slack notification

If `slack_webhook_url` is set, the broker POSTs a message. The header text is `🔐 Credential Access Request`. Fields are the tenant name, a truncated session id, action count, resource count, approval id, and request hash, plus an expiry. The payload has no approve button. A failed webhook does not block creation of the approval. The approver still calls the authenticated approve route.

## Audit Log

### Hash Chain

Each entry includes:
- Previous entry's hash
- Current entry data (tenant, action, timestamp, etc.)
- `entry_hash` is `SHA256(previous_hash + SHA256(canonical JSON of the entry fields))`
- Canonical JSON uses `sort_keys=True` and compact separators
- The timestamp inside that JSON is the shared `hash_timestamp` of the stored epoch milliseconds, so a DynamoDB `Decimal` and an exported numeric string verify the same way

**Genesis:** First entry has `previous_hash = "0" * 64`

**Properties:**
- Cannot delete entry without breaking chain
- Cannot reorder entries
- Cannot modify entry without recalculating hash

### KMS-Signed Checkpoints

The stack has two KMS keys:

- `KmsKeyId` (`KMS_KEY_ID`) is RSA_2048 with usage `SIGN_VERIFY`. Checkpoints call `kms:Sign` with `RSASSA_PKCS1_V1_5_SHA_256`. The signature is stored as hex. `kms:Sign` cannot use a symmetric key.
- `AuditEncryptionKeyId` (`S3_KMS_KEY_ID`) is a symmetric key. The audit bucket and checkpoint objects use it for SSE-KMS. S3 cannot use the RSA signing key as a CMK.

The DynamoDB stream handler signs a checkpoint when a tenant's stored entry count crosses a multiple of 100. `AuditLogger.create_checkpoint` can also be called directly. The signed payload is canonical JSON of `checkpoint_id`, `tenant_id`, `start_log_id`, `end_log_id`, `entry_count`, and `final_hash`.

**Verification (offline):**
1. Export the audit log, or download the export from S3
2. Download the checkpoint object
3. Verify the hash chain
4. Verify the signature with the RSA public key from `kms:GetPublicKey` on `KmsKeyId`, converted to PEM

**Properties:**
- The signature checks with the RSA public key and PKCS1v15 SHA-256
- The symmetric key encrypts the object; it does not sign the checkpoint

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

## Request limits

The broker does not enforce a per-minute request rate. `Config.RATE_LIMIT_WINDOW` and `Config.RATE_LIMIT_MAX_REQUESTS` are unused.

Issuance rejects a new session when the tenant already has `metadata.max_agents` unexpired sessions. The default is 3.

The website limits signup and login to 5 attempts per 15 minutes and password reset to 3 per 15 minutes. Those checks allow the request if the rate-limit table call fails. Approval authorization rejects the request when the approver cannot be verified.

## Fail-Closed

AssumeBound fails closed on errors:

- Identity verification fails → 401
- The approver is not on `tenant.approvers`, or is the requester → 403
- AssumeRole fails → 403
- Unknown tenant → 404
- Policy validation fails, or the approval hash does not match → 400
- Approval required → 200 with `status: approval_required`

**Never returns partial credentials or allows unauthorized access.**

## Tenant Isolation

Each tenant has:
- An external ID sent on `AssumeRole`. The customer role template requires at least 32 characters
- A role ARN in the customer account
- Its own hash chain in the shared audit table, keyed by `tenant_id`

Session ids are random `token_urlsafe` values. They do not embed the tenant id. Audit and session lookups that are scoped to a tenant use the `tenant-timestamp-index` and `tenant-index` global secondary indexes. A caller who already has another tenant's `session_id` can pass it to `POST /v1/actions`.

## Monitoring

### Logs

The API writes structured Lambda logs. It does not publish custom CloudWatch metrics for AssumeRole, brokered-call latency, or approvals. Lambda's own invocation and error metrics are available. Platform alarms are described in `docs/DEPLOYMENT.md`.

### CloudTrail

STS `AssumeRole` is an AWS API call. With CloudTrail enabled, those events include:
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

- The broker rejects a GitHub OIDC token whose `exp` has passed
- Kubernetes token lifetime is whatever the cluster put in `exp`
- A sandbox token cannot outlive its parent session
- Laptop agent tokens expire after 300 seconds

**No persistent credentials to rotate.**

## Compliance

### SOC 2 Type II

- The audit log is evidence of broker actions
- Identity checks and the approver allowlist are the access controls in this service
- Incident steps are below

### ISO 27001

- Risk assessment: threat model
- Access control: identity verification
- Cryptography: KMS signing
- Logging: hash-chained audit log with an RSA-signed checkpoint

### HIPAA

- Audit trails: required
- Access controls: required
- Encryption: S3 audit objects use the symmetric KMS key. DynamoDB tables enable SSE. API traffic uses TLS
- Minimum necessary: session policies

## Best Practices

1. **Enable brokered mode**: Default, most secure
2. **Require approvals**: For production accounts
3. **Short TTLs**: 15-30 minutes for agents
4. **Review audit logs**: Weekly exports
5. **Verify chains**: Monthly offline verification
6. **Rotate external IDs**: Every 90 days
7. **Register K8s issuers**: One per cluster
8. **Restrict Slack webhooks**: Private channels
9. **Enable CloudTrail**: Track all AssumeRole
