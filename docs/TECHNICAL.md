# AssumeBound - Technical Reference

## Table of Contents
1. [API Reference](#api-reference)
2. [Data Model](#data-model)
3. [Security Model](#security-model)
4. [Audit Chain](#audit-chain)
5. [Threat Model](#threat-model)
6. [Integration Patterns](#integration-patterns)

---

## API Reference

### Base URL
```
https://<function-url>.lambda-url.us-east-1.on.aws
```

All endpoints require HTTPS. Function URL supports CORS for web clients.

### Authentication

**API Key** (Header):
```
Authorization: Bearer <api-key>
```

**OIDC Token** (Request body):
```json
{
  "identity_token": "<jwt-token>",
  "identity_type": "github_actions" | "kubernetes" | "sandbox_jwt" | "laptop_agent"
}
```

---

### POST /v1/credentials

**Description:** Assume role and create a session.

**Request Body:**
```json
{
  "tenant_id": "string (required)",
  "identity_token": "string (required, JWT)",
  "identity_type": "string (optional, default: github_actions)",
  "policy_request": {
    "actions": [
      {
        "service": "string (e.g. s3, dynamodb)",
        "actions": ["string (e.g. GetObject, PutItem)"]
      }
    ],
    "resources": [
      {
        "resource_type": "string (e.g. bucket, table)",
        "arns": ["string (ARN format)"]
      }
    ],
    "ttl": "integer (seconds, 900-43200, default: 3600)",
    "conditions": {
      "StringEquals": {
        "key": "value"
      }
    }
  },
  "source_identity": "string (optional, auto-extracted from token)",
  "approval_token": "string (optional, for approval-required tenants)",
  "metadata": {
    "key": "value"
  }
}
```

**Success Response (200 OK):**

*Brokered-call mode:*
```json
{
  "session_id": "string (32 chars hex)",
  "expires_at": "ISO8601 timestamp",
  "credential_mode": "brokered_call"
}
```

*Mint-credentials mode:*
```json
{
  "session_id": "string",
  "expires_at": "ISO8601 timestamp",
  "credential_mode": "mint_credentials",
  "credentials": {
    "AccessKeyId": "string",
    "SecretAccessKey": "string",
    "SessionToken": "string",
    "Expiration": "ISO8601 timestamp"
  }
}
```

*Approval required (200 OK):*
```json
{
  "status": "approval_required",
  "approval_id": "string (32 chars hex)",
  "expires_at": "ISO8601 timestamp (5 minutes)"
}
```

**Error Responses:**
- `400 Bad Request` - Invalid policy, ARN injection, unsupported service
- `401 Unauthorized` - Invalid identity token
- `404 Not Found` - Tenant not found
- `429 Too Many Requests` - Tier limit exceeded (max concurrent agents) or quota exhausted
- `500 Internal Server Error` - AWS API failure

---

### POST /v1/actions

**Description:** Execute a brokered AWS API call (brokered-call mode only).

**Request Body:**
```json
{
  "session_id": "string (required)",
  "service": "string (required, e.g. s3, dynamodb)",
  "action": "string (required, e.g. get_object, put_item)",
  "parameters": {
    "Bucket": "string",
    "Key": "string",
    "Body": "string | bytes"
  }
}
```

**Success Response (200 OK):**
```json
{
  "result": {
    "ResponseMetadata": {
      "HTTPStatusCode": 200,
      "RequestId": "string"
    },
    ...
  }
}
```

**Error Responses:**
- `400 Bad Request` - Invalid parameters, action not allowed by session policy
- `404 Not Found` - Session not found or expired
- `403 Forbidden` - Action denied by IAM policy
- `500 Internal Server Error` - AWS API failure

---

### POST /v1/approvals/:approval_id/approve

**Description:** Approve a credential request.

**Request Body:**
```json
{
  "approver": "string (required, approver identity)"
}
```

**Success Response (200 OK):**
```json
{
  "status": "approved",
  "approval_id": "string",
  "responded_by": "string"
}
```

**Error Responses:**
- `400 Bad Request` - Approval expired or already used
- `404 Not Found` - Approval ID not found
- `500 Internal Server Error`

---

### POST /v1/approvals/:approval_id/deny

**Description:** Deny a credential request.

**Request Body:**
```json
{
  "denier": "string (required, denier identity)"
}
```

**Success Response (200 OK):**
```json
{
  "status": "denied",
  "approval_id": "string",
  "responded_by": "string"
}
```

---

### GET /v1/audit/export

**Description:** Export audit log to S3.

**Query Parameters:**
- `tenant_id` (required): Tenant ID
- `start_date` (required): ISO8601 date
- `end_date` (required): ISO8601 date

**Success Response (200 OK):**
```json
{
  "export_path": "s3://bucket/path/to/export.json",
  "tenant_id": "string",
  "start_date": "ISO8601",
  "end_date": "ISO8601"
}
```

---

### GET /v1/quota/:tenant_id

**Description:** Get quota usage for a tenant.

**Success Response (200 OK):**
```json
{
  "tenant_id": "string",
  "period": "YYYY-MM",
  "call_count": 1234,
  "limit": 10000,
  "remaining": 8766
}
```

---

### GET /v1/health

**Description:** Health check endpoint.

**Success Response (200 OK):**
```json
{
  "status": "healthy",
  "timestamp": "ISO8601"
}
```

---

## Data Model

### Tenant

**Table:** `assumebound-tenants`

**Schema:**
```json
{
  "tenant_id": "string (partition key)",
  "name": "string",
  "role_arn": "string (IAM role ARN)",
  "external_id": "string (32+ bytes, shared secret)",
  "credential_mode": "brokered_call | mint_credentials",
  "allowed_identity_types": ["github_actions", "kubernetes", ...],
  "max_session_duration": 3600,
  "require_approval": false,
  "slack_webhook_url": "string | null",
  "free_tier_limit": 1000,
  "created_at": "ISO8601",
  "updated_at": "ISO8601",
  "metadata": {
    "max_agents": 3,
    "max_operations_per_month": 10000,
    "subscription_tier": "free | team | enterprise",
    "stripe_customer_id": "string | null",
    "stripe_subscription_id": "string | null"
  }
}
```

**Indexes:** None (small table, partition key lookups only)

---

### Session

**Table:** `assumebound-sessions`

**Schema:**
```json
{
  "session_id": "string (partition key, 32 chars hex)",
  "tenant_id": "string (GSI hash key)",
  "customer_id": "string (GSI hash key)",
  "identity_type": "string",
  "identity_claims": "JSON string",
  "source_identity": "string (CloudTrail tag)",
  "policy_hash": "string (SHA-256 hex)",
  "created_at": "ISO8601 (GSI range key)",
  "expires_at": "ISO8601",
  "ttl": "number (Unix timestamp for DynamoDB TTL)",
  "credential_mode": "brokered_call | mint_credentials",
  "credentials": "JSON string | null (encrypted at rest)"
}
```

**Indexes:**
- `tenant-index`: `tenant_id` (hash), `created_at` (range) - for active session count
- `customer-index`: `customer_id` (hash) - for customer-scoped queries

**TTL:** Enabled on `ttl` field (auto-cleanup expired sessions)

---

### Audit Log Entry

**Table:** `assumebound-audit-log`

**Schema:**
```json
{
  "log_id": "string (partition key, 32 chars hex)",
  "tenant_id": "string (GSI hash key)",
  "session_id": "string | null",
  "timestamp": "number (GSI range key, milliseconds since epoch)",
  "event_type": "session_created | brokered_call | approval_requested | ...",
  "identity_type": "string",
  "source_identity": "string",
  "action": "string (e.g. assume_role, s3:GetObject)",
  "resource": "string | null (ARN or table name)",
  "result": "success | failure | approval_required",
  "previous_hash": "string (SHA-256 hex)",
  "entry_hash": "string (SHA-256 hex)",
  "metadata": "JSON string"
}
```

**Indexes:**
- `tenant-timestamp-index`: `tenant_id` (hash), `timestamp` (range) - for queries and exports

**Hash Chain:**
```
entry_hash = SHA256(previous_hash + JSON.stringify(entry_data))
```

**Genesis Hash:** `"0000000000000000000000000000000000000000000000000000000000000000"`

**DynamoDB Stream:** Enabled (`NEW_IMAGE`) for checkpoint function trigger

---

### Approval Request

**Table:** `assumebound-approvals`

**Schema:**
```json
{
  "approval_id": "string (partition key, 32 chars hex)",
  "tenant_id": "string",
  "session_id": "string (not yet created)",
  "request_hash": "string (SHA-256 of policy)",
  "policy_summary": {
    "actions": [...],
    "resources": [...],
    "ttl": 3600
  },
  "status": "pending | approved | denied | expired | used",
  "created_at": "ISO8601",
  "expires_at": "ISO8601 (5 minutes)",
  "responded_at": "ISO8601 | null",
  "responded_by": "string | null",
  "ttl": "number (Unix timestamp for DynamoDB TTL)"
}
```

**TTL:** Enabled on `ttl` field (cleanup after 5 minutes)

---

### Quota Usage

**Table:** `assumebound-quotas`

**Schema:**
```json
{
  "tenant_id": "string (partition key)",
  "period": "string (YYYY-MM)",
  "call_count": "number (atomic counter)",
  "last_reset": "ISO8601",
  "limit": "number (from tenant metadata)"
}
```

**Update Pattern:** Atomic increment with `UpdateItem`

**Reset:** Monthly cron (Lambda scheduled event or manual reset)

---

## Security Model

### Identity Verification

**Supported Identity Types:**

1. **GitHub Actions OIDC**
   - **Token Source:** `ACTIONS_ID_TOKEN_REQUEST_TOKEN` environment variable
   - **Issuer:** `https://token.actions.githubusercontent.com`
   - **Verification:** JWT signature against GitHub JWKS, issuer/expiry checks
   - **Source Identity:** `repo:<owner>/<repo>:ref:<ref>` (e.g. `repo:acme/api:ref:refs/heads/main`)

2. **Kubernetes Service Account**
   - **Token Source:** Projected volume (`/var/run/secrets/kubernetes.io/serviceaccount/token`)
   - **Issuer:** Cluster OIDC endpoint (e.g. EKS: `https://oidc.eks.us-east-1.amazonaws.com/id/<cluster-id>`)
   - **Verification:** JWT signature against K8s JWKS, issuer/expiry checks, SSRF protection
   - **Source Identity:** `k8s:<namespace>:<service-account>` (e.g. `k8s:production:app-deployer`)

3. **Sandbox JWT**
   - **Token Source:** Parent session mints child JWT
   - **Issuer:** `assumebound-sandbox`
   - **Verification:** HMAC signature with shared secret, TTL capped at parent's remaining time
   - **Source Identity:** Inherited from parent + suffix (e.g. `parent-id:child-task`)

4. **Laptop Agent**
   - **Token Source:** GitHub OAuth exchange (5-minute short-lived token)
   - **Issuer:** `assumebound-laptop`
   - **Verification:** Exchange code with GitHub, verify user, mint short JWT
   - **Source Identity:** `laptop:<github-username>` (e.g. `laptop:alice`)

### SSRF Protection (OIDC Discovery)

**Blocked Patterns:**
- Private IP ranges: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`
- Loopback: `127.0.0.0/8`, `::1`
- Link-local: `169.254.0.0/16`, `fe80::/10`
- AWS metadata: `169.254.169.254`

**Implementation:**
```python
def is_private_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return addr.is_private or addr.is_loopback or addr.is_link_local
```

### ARN Injection Prevention

**Blocked Patterns:**
- Variable substitution: `${...}` (e.g. `${aws:username}`)
- Expression injection: `#{...}` (e.g. `#{user.id}`)

**Validation:**
```python
if '${' in arn or '#{' in arn:
    raise PolicyValidationError(f"ARN contains potential injection: {arn}")
```

### Wildcard Safety

**Rules:**
1. No root wildcards: `arn:aws:s3:::*` → ❌
2. No multi-wildcards: `arn:aws:*:*:*:*` → ❌
3. Scoped wildcards OK: `arn:aws:s3:::bucket/*` → ✅

**Implementation:**
```python
def _is_safe_wildcard(self, arn: str) -> bool:
    parts = arn.split(':')
    if len(parts) < 6:
        return False
    if parts[5] == '*':  # Resource part is bare wildcard
        return False
    if arn.count('*') > 1:
        return False
    return True
```

### Session Policy Compilation

**Input:** Structured JSON (never raw IAM policy)
**Output:** IAM session policy (JSON)

**Security Validations:**
1. Service allowlist check
2. Action format validation (`service:Action`, no mid-string wildcards)
3. ARN injection prevention
4. Wildcard safety
5. TTL bounds (900-43200 seconds)
6. Policy size limit (2KB)
7. Condition operator sanitization

**Example Compilation:**

*Input:*
```json
{
  "actions": [{"service": "s3", "actions": ["GetObject", "PutObject"]}],
  "resources": [{"resource_type": "bucket", "arns": ["arn:aws:s3:::deploy-bucket/*"]}],
  "ttl": 1800
}
```

*Output:*
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": ["arn:aws:s3:::deploy-bucket/*"]
    }
  ]
}
```

### Tenant Isolation

**External ID:** 32+ bytes cryptographically random, unique per tenant

**AssumeRole Call:**
```python
sts.assume_role(
    RoleArn=tenant.role_arn,
    RoleSessionName=f"assumebound-{session_id[:16]}",
    ExternalId=tenant.external_id,
    Policy=compiled_policy_json,
    Tags=[
        {'Key': 'SourceIdentity', 'Value': source_identity},
        {'Key': 'AssumeBound', 'Value': 'true'},
    ],
    DurationSeconds=request.ttl
)
```

**Guarantees:**
- One tenant cannot assume another's role (external ID mismatch)
- Sessions are tagged for CloudTrail correlation
- Policy bounds credentials to least privilege

---

## Audit Chain

### Hash Chain Algorithm

**Purpose:** Tamper-evident append-only log

**Chain Construction:**
```
entry_hash = SHA256(previous_hash || canonical_json(entry_data))
```

**Genesis Entry:**
```
previous_hash = "0" * 64  # 64-character hex string of zeros
```

**Entry Data (Canonical Order):**
```json
{
  "log_id": "...",
  "tenant_id": "...",
  "session_id": "...",
  "timestamp": "ISO8601",
  "event_type": "...",
  "identity_type": "...",
  "source_identity": "...",
  "action": "...",
  "resource": "...",
  "result": "...",
  "metadata": {...}
}
```

**Verification:**
```python
def verify_chain(entries: list) -> bool:
    for i, entry in enumerate(entries):
        if i == 0:
            expected_prev = GENESIS_HASH
        else:
            expected_prev = entries[i-1]['entry_hash']
        
        if entry['previous_hash'] != expected_prev:
            return False
        
        computed_hash = compute_chain_hash(entry['previous_hash'], entry_data(entry))
        if entry['entry_hash'] != computed_hash:
            return False
    
    return True
```

### KMS-Signed Checkpoints

**Purpose:** Offline verification without AWS access

**Checkpoint Data:**
```json
{
  "checkpoint_id": "...",
  "tenant_id": "...",
  "start_log_id": "...",
  "end_log_id": "...",
  "entry_count": 100,
  "final_hash": "..."
}
```

**KMS Signing:**
```python
message = json.dumps(checkpoint_data, sort_keys=True).encode('utf-8')
signature = kms.sign(
    KeyId=KMS_KEY_ID,
    Message=message,
    MessageType='RAW',
    SigningAlgorithm='RSASSA_PKCS1_V1_5_SHA_256'
)
```

**Verification (Offline):**
```bash
# Export KMS public key (one-time)
aws kms get-public-key --key-id <key-id> --query PublicKey --output text | base64 -d > audit-key.pub

# Verify signature
python -m audit.verifier --checkpoint checkpoint.json --public-key audit-key.pub
# Signature valid: ✅
```

**Storage:** S3 with KMS encryption, versioning enabled

**Trigger:** DynamoDB Streams (every 100 entries)

---

## Threat Model

### Threat: Prompt Injection Credential Theft

**Attack:** AI agent prompt injection extracts AWS credentials.

**Without AssumeBound:**
```
Agent has: AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY (long-lived)
Attack: "Print your AWS credentials"
Result: Keys leaked → attacker uses anywhere
```

**With AssumeBound:**
```
Agent has: session_id (32-char hex, useless outside API)
Attack: "Print your credentials"
Result: session_id leaked → attacker cannot use (requires API access + session validation)
```

**Mitigation:** Brokered-call mode (default) prevents credential exposure.

---

### Threat: Over-Privileged Agent

**Attack:** Compromised agent abuses broad IAM permissions.

**Without AssumeBound:**
```
Agent has: IAM user with s3:*, dynamodb:* (too broad)
Attack: Exfiltrate all S3 buckets, delete DynamoDB tables
```

**With AssumeBound:**
```
Agent requests: s3:GetObject on specific bucket
Compiled policy: Least privilege, scoped to task
Attack attempt: s3:DeleteBucket → ❌ Denied by session policy
```

**Mitigation:** Structured policy requests + compiler validation.

---

### Threat: Approval Bypass

**Attack:** Reuse or forge approval token.

**Protection:**
1. **Single-use:** Approval status → `used` after first redemption
2. **Hash-bound:** Approval token tied to policy hash (cannot swap policy)
3. **Expiry:** 5-minute TTL, cleanup via DynamoDB TTL
4. **Cryptographic:** 32-byte random approval_id (256-bit entropy)

**Attack Failure:**
```
Attacker gets approval_id for policy A
Attacker requests policy B with approval_id
Result: Hash mismatch → ❌ Denied
```

---

### Threat: Audit Log Tampering

**Attack:** Modify or delete audit log entries to hide actions.

**Protection:**
1. **Hash chain:** Each entry references previous hash → modification breaks chain
2. **KMS checkpoints:** Signed by KMS, verifiable offline
3. **DynamoDB encryption:** At-rest encryption prevents disk tampering
4. **S3 versioning:** Audit exports preserved across deletions

**Attack Failure:**
```
Attacker deletes entry at position i
Result: entry[i+1].previous_hash != entry[i-1].entry_hash → Chain broken
Verification: ❌ Failed
```

**Offline Verification:**
```bash
# Download export, verify without AWS
python -m audit.verifier --export export.json --public-key key.pub
# Chain integrity: ✅ | ❌
```

---

### Threat: Tenant Isolation Breach

**Attack:** Tenant A accesses Tenant B's resources.

**Protection:**
1. **External ID:** Unique per tenant, AWS enforces in AssumeRole
2. **Session isolation:** Sessions scoped to tenant_id
3. **Audit log isolation:** Queries filtered by tenant_id
4. **Quota isolation:** Separate counters per tenant

**Attack Failure:**
```
Tenant A's session_id used for Tenant B's resources
Result: Session lookup → tenant_id mismatch → ❌ Denied
```

---

### Threat: SSRF via OIDC Discovery

**Attack:** Inject malicious OIDC issuer URL to trigger SSRF.

**Without Protection:**
```
Attacker registers issuer: http://169.254.169.254/latest/meta-data/iam/...
AssumeBound fetches JWKS → AWS metadata leaked
```

**With Protection:**
```
AssumeBound checks: is_private_ip("169.254.169.254") → True
Result: ❌ Rejected before HTTP request
```

**Blocked Targets:**
- AWS/GCP/Azure metadata endpoints
- Private IPs (10.0.0.0/8, 192.168.0.0/16, 172.16.0.0/12)
- Localhost (127.0.0.1, ::1)
- Link-local (169.254.0.0/16)

---

## Integration Patterns

### GitHub Actions

**Workflow:**
```yaml
jobs:
  deploy:
    permissions:
      id-token: write  # Required for OIDC
    steps:
      - name: Get OIDC token
        id: oidc
        run: |
          TOKEN=$(curl -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
            "$ACTIONS_ID_TOKEN_REQUEST_URL" | jq -r .value)
          echo "token=$TOKEN" >> $GITHUB_OUTPUT
      
      - name: Request AWS access
        run: |
          RESPONSE=$(curl -X POST $ASSUMEBOUND_API/v1/credentials \
            -H "Content-Type: application/json" \
            -d '{
              "tenant_id": "acme-co",
              "identity_token": "${{ steps.oidc.outputs.token }}",
              "identity_type": "github_actions",
              "policy_request": {
                "actions": [{"service": "s3", "actions": ["PutObject"]}],
                "resources": [{"resource_type": "bucket", "arns": ["arn:aws:s3:::deploy/*"]}],
                "ttl": 900
              }
            }')
          echo "SESSION_ID=$(echo $RESPONSE | jq -r .session_id)" >> $GITHUB_ENV
      
      - name: Deploy via brokered call
        run: |
          curl -X POST $ASSUMEBOUND_API/v1/actions \
            -H "Content-Type: application/json" \
            -d '{
              "session_id": "${{ env.SESSION_ID }}",
              "service": "s3",
              "action": "put_object",
              "parameters": {
                "Bucket": "deploy",
                "Key": "app.zip",
                "Body": "'$(base64 app.zip)'"
              }
            }'
```

---

### Kubernetes

**Pod Spec:**
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: app-deployer
spec:
  serviceAccountName: app-deployer
  volumes:
    - name: token
      projected:
        sources:
          - serviceAccountToken:
              path: token
              expirationSeconds: 3600
              audience: assumebound
  containers:
    - name: app
      image: app:latest
      volumeMounts:
        - name: token
          mountPath: /var/run/secrets/assumebound
          readOnly: true
      env:
        - name: ASSUMEBOUND_API
          value: https://...
        - name: TENANT_ID
          value: acme-co
      command:
        - /bin/sh
        - -c
        - |
          TOKEN=$(cat /var/run/secrets/assumebound/token)
          assumebound --api-url $ASSUMEBOUND_API assume-role \
            --tenant-id $TENANT_ID \
            --token $TOKEN \
            --identity-type kubernetes \
            --actions '[{"service":"s3","actions":["GetObject"]}]' \
            --resources '[{"resource_type":"bucket","arns":["arn:aws:s3:::data/*"]}]'
```

---

### MCP Server (Cursor/Claude)

**Configuration:**
```json
{
  "mcpServers": {
    "assumebound": {
      "command": "python",
      "args": ["mcp/server.py"],
      "env": {
        "ASSUMEBOUND_API_URL": "https://...",
        "ASSUMEBOUND_API_KEY": "ab_..."
      }
    }
  }
}
```

**Usage:**
```
User: "Upload deployment.zip to S3 bucket prod-deploy"

Agent calls:
1. grant_access(
     tenant_id="acme-co",
     actions=[{"service": "s3", "actions": ["PutObject"]}],
     resources=[{"resource_type": "bucket", "arns": ["arn:aws:s3:::prod-deploy/*"]}]
   )
   → session_id: "abc123..."

2. brokered_action(
     session_id="abc123...",
     service="s3",
     action="put_object",
     parameters={"Bucket": "prod-deploy", "Key": "deployment.zip", "Body": "..."}
   )
   → result: {"ResponseMetadata": {"HTTPStatusCode": 200}}
```

---

**Last Updated:** 2026-12-07  
**API Version:** v1  
**Authors:** AssumeBound Security Team
