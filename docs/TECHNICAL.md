# AssumeBound technical reference

What the code in this repository actually implements. Routes, fields, and limits below are taken from `src/api.py`, `src/models.py`, `src/broker/`, `src/audit/`, `src/approvals/`, `src/auth/`, `template.yaml`, `cli/assumebound`, and `mcp/server.py`.

## API

The Lambda handler is `api.handler` (`src/api.py`). It uses AWS Lambda Powertools `APIGatewayHttpResolver` and is exposed with a Function URL (`AuthType: NONE`, CORS `AllowOrigins: *`, methods `POST` and `GET`).

There is no authentication check on these routes. Callers pass `tenant_id` and an identity token in the body. The handler does not read an `Authorization` header.

### `POST /v1/credentials`

Creates a session.

Request body (Pydantic `AssumeRoleRequest`, plus fields the handler reads itself):

| Field | Required | Notes |
| --- | --- | --- |
| `tenant_id` | yes | DynamoDB key in `assumebound-tenants` |
| `identity_token` | yes | Verified by `IdentityVerifier` |
| `policy_request` | yes | See session policy below |
| `approval_token` | no | Required when the tenant has `require_approval` and the caller is retrying |
| `identity_type` | yes | One of `github_actions`, `kubernetes`, `sandbox_jwt`, `laptop_agent`. The CLI flag defaults to `github_actions` |
| `metadata` | no | Passed to identity verification. Kubernetes needs `issuer_url`. Sandbox JWTs need `parent_session_id` |

The handler derives the source identity from the verified claims. A `source_identity` value in the body is not used.

`policy_request`:

| Field | Notes |
| --- | --- |
| `actions` | List of `{service, actions[]}`. Service must be in the compiler allowlist. Each action must match `service:Name` with no mid-string `*` |
| `resources` | List of `{resource_type, arns[]}`. Every ARN must start with `arn:aws:` and must not contain `${` or `#{` |
| `ttl` | Seconds, 900–43200, default 3600 |
| `conditions` | Optional. Only `StringEquals`, `StringLike`, `StringNotEquals`, `DateGreaterThan`, `DateLessThan`, `IpAddress`, `NotIpAddress`, `ArnLike`, `ArnEquals` are kept, and only when keys and values contain neither `${` nor `#{` |

Allowlisted services: `s3`, `dynamodb`, `ec2`, `lambda`, `sqs`, `sns`, `cloudwatch`, `logs`, `secretsmanager`, `ssm`, `rds`, `ecs`, `ecr`, `elasticache`, `kinesis`.

Compiled policy size must be at most 2048 bytes (`Config.MAX_POLICY_SIZE`). A wildcard ARN is rejected when the resource segment is `*`, the ARN has fewer than 6 colon-separated parts, or it contains more than one `*`.

Handler order:

1. Load the tenant. Missing tenant raises `TenantNotFoundError`, returned as HTTP 404.
2. Verify the identity token. The identity type must be one of the four values and must be in `tenant.allowed_identity_types`.
3. Reject the request with HTTP 429 when the number of unexpired sessions is at least `metadata.max_agents` (default 3). The body is `{"error": "Tier limit exceeded: maximum concurrent agents reached"}`.
4. If `require_approval` is true and no `approval_token` was sent, store a pending approval (5 minutes, `Config.MAX_APPROVAL_AGE`) and, when `slack_webhook_url` is set, POST a Slack message. Response:

```json
{"status": "approval_required", "approval_id": "<token>", "expires_at": "<iso8601>"}
```

5. If `approval_token` is set, `check_approval` requires status `approved`, an unexpired row, and a `request_hash` equal to the compiled policy hash. A match marks the approval `used`.
6. `CredentialBroker.assume_role` calls STS `AssumeRole` with `ExternalId`, the compiled session policy, tags `AssumeBound`, `TenantId`, `SessionId`, and a `SourceIdentity` sanitized to the STS charset and truncated to 64 characters. Duration is clamped to 900–43200 seconds and to `tenant.max_session_duration`.
7. STS credentials are stored on the session for both modes. The HTTP response includes them only when `tenant.credential_mode` is `mint_credentials`.

Success body:

```json
{"session_id": "<token>", "expires_at": "<iso8601>", "credential_mode": "brokered_call"}
```

Mint mode adds `credentials` with `AccessKeyId`, `SecretAccessKey`, `SessionToken`, and `Expiration`.

`session_id` is `secrets.token_urlsafe(32)`.

### `POST /v1/actions`

Brokered call. Body: `session_id`, `service`, `action`, `parameters` (object).

`make_brokered_call` rejects the call unless `credential_mode` is `brokered_call`, the session has a `credentials` dict, `expires_at` is in the future, and the action is in the stored session policy. A session created by `POST /v1/credentials` in brokered mode stores the STS keys and does not return them.

When credentials are present, the handler builds a boto3 client for `service` and calls the snake_case form of `action` (`GetObject` becomes `get_object`). Parameter strings containing `${` or `#{` are rejected. `ResponseMetadata` is stripped from the AWS response. The HTTP body is `{"result": <response>}`.

Unknown session: HTTP 404 `{"error": "Session not found"}`.

### `POST /v1/approvals/<approval_id>/approve`

Body fields `identity_token` and `identity_type`. The token is verified, and the resulting identity must be on `tenant.approvers` and must not equal `requested_by`. Response:

```json
{"status": "approved", "approval_id": "<id>", "responded_by": "<approver>"}
```

### `POST /v1/approvals/<approval_id>/deny`

Same identity check as approve. Body status is `"denied"`.

### `GET /v1/audit/export`

Query parameters `tenant_id`, `start_date`, `end_date` (`datetime.fromisoformat`). Missing `tenant_id` is HTTP 400. Writes JSON to `s3://<AUDIT_BUCKET>/exports/<tenant_id>/<id>.json` with KMS encryption and returns:

```json
{"export_path": "s3://...", "tenant_id": "...", "start_date": "...", "end_date": "..."}
```

### `GET /v1/health`

```json
{"status": "healthy", "timestamp": "<utc iso8601>"}
```

### Errors

`AuthenticationError` is HTTP 401, `AuthorizationError` is HTTP 403, and `TenantNotFoundError` is HTTP 404. Other `AssumeBoundError` subclasses, including `ApprovalInvalidError`, are HTTP 400. Each of those bodies is `{"error": "<message>"}`. Unhandled exceptions become HTTP 500 `{"error": "Internal server error"}`. The concurrent-session check returns HTTP 429 before that mapping.

`Config.RATE_LIMIT_MAX_REQUESTS` (100) and `RATE_LIMIT_WINDOW` (60) exist, and `template.yaml` creates `assumebound-rate-limits`. `src/api.py` never reads them. `RateLimitError` is defined and not raised by the handler.

## Data model

DynamoDB tables in `template.yaml`. All use on-demand capacity (`PAY_PER_REQUEST`) and SSE.

| Table | Partition key | Other |
| --- | --- | --- |
| `assumebound-tenants` | `tenant_id` | Point-in-time recovery |
| `assumebound-sessions` | `session_id` | GSIs `tenant-index` (`tenant_id`, `created_at`), `customer-index` (`customer_id`). TTL attribute `ttl` |
| `assumebound-audit-log` | `log_id` | GSI `tenant-timestamp-index` (`tenant_id`, `timestamp`). Stream `NEW_IMAGE` |
| `assumebound-approvals` | `approval_id` | TTL `ttl` |
| `assumebound-customers` | `customer_id` | GSI `email-index` |
| `assumebound-api-keys` | `api_key_id` | GSI `customer-index` |
| `assumebound-rate-limits` | `limit_key` | TTL `ttl` |
| `assumebound-verification-tokens` | `token` | GSI `email-index`. TTL `ttl` |
| `assumebound-laptop-exchanges` | `state_token` | TTL `ttl`. Laptop login state |

The Lambda environment sets `TENANTS_TABLE`, `SESSIONS_TABLE`, `AUDIT_LOG_TABLE`, `AUDIT_BUCKET`, `APPROVALS_TABLE`, `LAPTOP_EXCHANGES_TABLE`, `KMS_KEY_ID` (RSA signing key), `S3_KMS_KEY_ID` (symmetric key for the audit bucket), `LAPTOP_SIGNING_KEY`, `POWERTOOLS_SERVICE_NAME=assumebound`, and `LOG_LEVEL=INFO`.

S3 bucket `assumebound-audit-<account id>`: SSE-KMS with the symmetric key, public access blocked, versioning on, object expiration 2555 days, noncurrent versions expire after 30 days.

The signing key is RSA_2048 with usage `SIGN_VERIFY`. The Lambda role may `kms:Sign`, `kms:Verify`, `kms:DescribeKey`, `kms:GetPublicKey`, and `sts:AssumeRole` on `*`.

Tenant fields used by `get_tenant`: `tenant_id`, `name`, `role_arn`, `external_id`, `credential_mode` (default `brokered_call`), `allowed_identity_types` (default `["github_actions"]`), `approvers` (default `[]`), `oidc_issuers` (also read from `identity_issuers`), `max_session_duration` (default 3600), `require_approval` (default false), `slack_webhook_url`, `created_at`, `updated_at`, `metadata` (JSON string, default `{}`).

`create_credentials` rejects an `identity_type` that is not in `allowed_identity_types`. `metadata.max_agents` defaults to 3 and caps concurrent unexpired sessions.

## Security model

### Identities

`IdentityType` in `src/models.py`:

| Value | Verifier | Source identity string |
| --- | --- | --- |
| `github_actions` | GitHub Actions OIDC JWT | `github_actions:<repository>:<actor>` |
| `kubernetes` | OIDC JWT for `metadata.issuer_url` | `kubernetes:<namespace>:<service_account>` |
| `sandbox_jwt` | JWT tied to `metadata.parent_session_id` | `sandbox:<parent_session_id>:<sandbox_id>` |
| `laptop_agent` | Token from `LaptopAuthenticator` | `laptop_agent:<github_username>` |

`LaptopAuthenticator.TOKEN_TTL` is 300 seconds. `POST /v1/auth/laptop/start` stores the exchange state in `assumebound-laptop-exchanges` and returns `state_token` plus `https://api.github.com/login/oauth/authorize`. `POST /v1/auth/laptop/exchange` turns a GitHub access token into a `laptop_agent` identity token. The signing key is the `LAPTOP_SIGNING_KEY` environment variable.

OIDC discovery is implemented in `src/auth/oidc.py` (SSRF checks live there). This document does not restate behavior that file was not executed to demonstrate.

### AssumeRole

Customer trust is the role in `examples/customer-onboarding.yaml`: principal `arn:aws:iam::<AssumeBoundAccountId>:root`, condition `sts:ExternalId` equal to the parameter `ExternalId` (minimum length 32). The attached policy is a `Deny` on `*` plus `sts:GetCallerIdentity`, `iam:GetUser`, and `iam:GetRole`. Session permissions come from the compiled session policy, not from that deny.

`PolicyCompiler.add_default_deny` exists and is not called from `assume_role`.

### Approvals

`approval_id` is `token_urlsafe(32)`. Status moves `pending` → `approved` or `denied`. The stored `request_hash` is the compiled policy hash, and `check_approval` compares that same value. A different policy is `Request hash mismatch`. Expiry is 300 seconds. Approve and deny verify `identity_token` and `identity_type`. The resulting identity must be on `tenant.approvers` and must not be `requested_by`. Slack delivery is a webhook POST (`src/approvals/approval_manager.py`) with tenant name, a truncated session id, action count, resource count, approval id, and request hash. Failures are swallowed. There are no Slack interactive buttons in that payload.

## Audit chain

`AuditLogger.GENESIS_HASH` is 64 zero characters.

Each entry stores `previous_hash` and `entry_hash`. The chain hash is SHA-256 of `previous_hash` concatenated with the SHA-256 of canonical JSON (`sort_keys=True`, compact separators) of the entry fields. `verify_chain` walks `tenant-timestamp-index` in ascending order and recomputes that hash.

`create_checkpoint` takes the latest entries (default 100), signs `json.dumps(checkpoint_data, sort_keys=True)` with KMS `RSASSA_PKCS1_V1_5_SHA_256`, and writes `checkpoints/<tenant_id>/<checkpoint_id>.json` to the audit bucket. `src/audit_checkpoint.py` is the stream handler (`AuditCheckpointHandler` in the template, batch size 100, maximum batching window 60 seconds).

`src/audit/verifier.py` is the offline checker. It is not invoked by the API.

## Threat model

The controls below are the ones the code attempts. Gaps that are visible in the same code are listed with them.

| Threat | What the code does |
| --- | --- |
| Long-lived keys in the agent | Mint mode returns STS credentials scoped by the session policy and `ExternalId`. Brokered mode stores those keys on the session and omits them from the HTTP response. `/v1/actions` uses the stored keys |
| Caller-supplied IAM JSON | The compiler accepts structured actions, resources, and TTL only |
| ARN injection | `${` and `#{` rejected in ARNs and in brokered parameter strings |
| Broad wildcards | Resource segment `*` and more than one `*` rejected |
| Confused deputy across tenants | `ExternalId` on `AssumeRole`, unique per tenant when the customer template is used |
| Forged GitHub or Kubernetes identity | JWT verification in `src/auth/oidc.py` |
| Approval reused for a different policy | `request_hash` is the compiled policy hash. A different policy does not match, and a successful use marks the approval `used` |
| Quiet audit edits | Hash chain plus KMS-signed checkpoint objects |
| Approval endpoint abuse | Approve and deny verify `identity_token`. The actor must be on `tenant.approvers` and must not be the requester |
| Public Function URL | `AuthType: NONE`. Anyone who can reach the URL can call the routes |

## Website routes

Next.js pages: `/`, `/signup`, `/login`, `/dashboard`, `/demo`.

API routes under `website/src/pages/api/`:

| Route | Methods | Behavior in the committed handler |
| --- | --- | --- |
| `/api/auth/signup` | POST | `name`, `email`, `password`. Calls `checkRateLimit` (5 per 15 minutes per IP). Creates a customer, sets a `session_id` cookie, returns `csrf_token` |
| `/api/auth/login` | POST | Email and password. Session cookie and `csrf_token` |
| `/api/auth/logout` | | Clears the session |
| `/api/auth/me` | | Current customer |
| `/api/auth/request-reset` | | Password reset request. No page in `website/src/pages/` calls it |
| `/api/auth/reset-password` | | Reset. No matching page |
| `/api/dashboard/tenant` | GET, PUT | GET returns the tenant. PUT accepts `aws_account_id`, `role_arn`, `identity_issuers` and, if none exists, creates a tenant |
| `/api/dashboard/api-keys` | GET, POST, DELETE | POST body `{name}` returns `api_key` once. DELETE body `{api_key_id}` revokes |

Those handlers import `website/src/lib/*` (`db`, `auth`, `middleware`, `sessions`, `rateLimit`, `apiKeys`, `tokens`, `email`, `validateSecrets`, `useAuth`). `.gitignore` ignores `/lib/` and `/lib64/` at the repository root, so `website/src/lib` is in the tree.

## CLI and MCP

`cli/assumebound` prints `json.dumps` of the parsed HTTP body. It does not pretty-print errors beyond `HTTP Error:` plus the response text. Commands: `assume-role`, `call`, `approve`, `deny`, `export`. Global flag `--api-url` is required. Paths match the `/v1/...` routes above.

`mcp/server.py` exposes tools `grant_access` and `brokered_action` on stdio. The only environment variable it reads is `ASSUMEBOUND_API_URL` (default `http://localhost:8080`). It does not send an API key. Approval responses are the text:

```
⏳ Approval required

Approval ID: ...
Expires: ...

Please approve this request and retry with the approval token.
```

Granted access:

```
✅ Access granted

Session ID: ...
Expires: ...
Mode: ...
```

`examples/github-actions.yaml` posts to `${ASSUMEBOUND_API_URL}/v1/credentials` and `/v1/actions`. `/assume-role` and `/brokered-call` are registered aliases of those routes.
