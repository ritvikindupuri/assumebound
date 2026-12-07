# AssumeBound technical reference

What the code in this repository actually implements. Routes, fields, and limits below are taken from `src/api.py`, `src/models.py`, `src/broker/`, `src/audit/`, `src/approvals/`, `src/auth/`, `src/quota/`, `template.yaml`, `cli/assumebound`, and `mcp/server.py`.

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
| `source_identity` | no | If omitted, taken from verified claims |
| `approval_token` | no | Required when the tenant has `require_approval` and the caller is retrying |
| `identity_type` | no | Default `github_actions`. One of `github_actions`, `kubernetes`, `sandbox_jwt`, `laptop_agent` |
| `metadata` | no | Passed to identity verification. Kubernetes needs `issuer_url`. Sandbox JWTs need `parent_session_id` |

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

1. Load the tenant. Missing tenant raises `TenantNotFoundError`, returned as HTTP 400.
2. Count sessions for the tenant (`tenant-index`, filter `expires_at > now`). If the count is greater than or equal to `metadata.max_agents` (default 3), return HTTP 429 `{error: "Tier limit exceeded: maximum concurrent agents reached"}` and write an audit event `tier_limit_exceeded`.
3. `QuotaManager.check_and_increment`. Over the quota raises `QuotaExceededError` (HTTP 400). The limit stored on the quota row is `tenant.free_tier_limit` (default 1000), not `metadata.max_operations_per_month`.
4. Verify the identity token.
5. If `require_approval` is true and no `approval_token` was sent, store a pending approval (5 minutes, `Config.MAX_APPROVAL_AGE`) and, when `slack_webhook_url` is set, POST a Slack message. Response:

```json
{"status": "approval_required", "approval_id": "<token>", "expires_at": "<iso8601>"}
```

6. If `approval_token` is set, `check_approval` requires status `approved`, an unexpired row, and `verify_hash(policy_summary, request_hash)`.
7. `CredentialBroker.assume_role` calls STS `AssumeRole` with `ExternalId`, the compiled session policy, tags `AssumeBound`, `TenantId`, `SessionId`, and `SourceIdentity` truncated to 64 characters. Duration is `min(ttl, tenant.max_session_duration)`.
8. Credentials are copied onto the session only when `tenant.credential_mode` is `mint_credentials`. They are omitted for `brokered_call`.

Success body:

```json
{"session_id": "<token>", "expires_at": "<iso8601>", "credential_mode": "brokered_call"}
```

Mint mode adds `credentials` with `AccessKeyId`, `SecretAccessKey`, `SessionToken`, and `Expiration`.

`session_id` is `secrets.token_urlsafe(32)`.

### `POST /v1/actions`

Brokered call. Body: `session_id`, `service`, `action`, `parameters` (object).

`make_brokered_call` rejects the call unless `credential_mode` is `brokered_call`, the session has a `credentials` dict, and `expires_at` is in the future. `assume_role` only fills `credentials` for `mint_credentials`, and the credentials route does not return keys in brokered mode. A session created by the current `POST /v1/credentials` path therefore has nothing for `/v1/actions` to use.

When credentials are present, the handler builds a boto3 client for `service` and calls the snake_case form of `action` (`GetObject` becomes `get_object`). Parameter strings containing `${` or `#{` are rejected. `ResponseMetadata` is stripped from the AWS response. The HTTP body is `{"result": <response>}`.

Unknown session: HTTP 404 `{"error": "Session not found"}`.

### `POST /v1/approvals/<approval_id>/approve`

Body field `approver` (default `"unknown"`). Sets status to `approved` and `responded_by`. These routes do not check an approver credential. Response:

```json
{"status": "approved", "approval_id": "<id>", "responded_by": "<approver>"}
```

### `POST /v1/approvals/<approval_id>/deny`

Body field `denier` (default `"unknown"`). Same shape with `"status": "denied"`.

### `GET /v1/audit/export`

Query parameters `tenant_id`, `start_date`, `end_date` (`datetime.fromisoformat`). Missing `tenant_id` is HTTP 400. Writes JSON to `s3://<AUDIT_BUCKET>/exports/<tenant_id>/<id>.json` with KMS encryption and returns:

```json
{"export_path": "s3://...", "tenant_id": "...", "start_date": "...", "end_date": "..."}
```

### `GET /v1/quota/<tenant_id>`

Returns `tenant_id`, `period` (`YYYY-MM`), `call_count`, `limit`, `remaining` (`max(0, limit - call_count)`). No row is HTTP 404 `{"error": "Usage not found"}`.

### `GET /v1/health`

```json
{"status": "healthy", "timestamp": "<utc iso8601>"}
```

### Errors

`AssumeBoundError` subclasses become HTTP 400 `{"error": "<message>"}`. Unhandled exceptions become HTTP 500 `{"error": "Internal server error"}`. The tier-limit path is the 429 above.

`Config.RATE_LIMIT_MAX_REQUESTS` (100) and `RATE_LIMIT_WINDOW` (60) exist, and `template.yaml` creates `assumebound-rate-limits`. `src/api.py` never reads them. `RateLimitError` is defined and not raised by the handler.

## Data model

DynamoDB tables in `template.yaml`. All use on-demand billing and SSE.

| Table | Partition key | Other |
| --- | --- | --- |
| `assumebound-tenants` | `tenant_id` | Point-in-time recovery |
| `assumebound-sessions` | `session_id` | GSIs `tenant-index` (`tenant_id`, `created_at`), `customer-index` (`customer_id`). TTL attribute `ttl` |
| `assumebound-audit-log` | `log_id` | GSI `tenant-timestamp-index` (`tenant_id`, `timestamp`). Stream `NEW_IMAGE` |
| `assumebound-approvals` | `approval_id` | TTL `ttl` |
| `assumebound-quotas` | `tenant_id` | |
| `assumebound-customers` | `customer_id` | GSI `email-index` |
| `assumebound-api-keys` | `api_key_id` | GSI `customer-index` |
| `assumebound-rate-limits` | `limit_key` | TTL `ttl` |
| `assumebound-webhook-events` | `event_id` | TTL `ttl` |
| `assumebound-verification-tokens` | `token` | GSI `email-index`. TTL `ttl` |

The Lambda environment sets `TENANTS_TABLE`, `SESSIONS_TABLE`, `AUDIT_LOG_TABLE`, `AUDIT_BUCKET`, `KMS_KEY_ID`, `POWERTOOLS_SERVICE_NAME=assumebound`, `LOG_LEVEL=INFO`. `APPROVALS_TABLE` and `QUOTAS_TABLE` default in code to `assumebound-approvals` and `assumebound-quotas`.

S3 bucket `assumebound-audit-<account id>`: KMS default encryption, public access blocked, versioning on, object expiration 2555 days, noncurrent versions expire after 30 days.

KMS key alias `alias/assumebound-audit`. The Lambda role may `kms:Sign`, `kms:Verify`, `kms:DescribeKey`, `kms:GetPublicKey`, and `sts:AssumeRole` on `*`.

Tenant fields used by `get_tenant`: `tenant_id`, `name`, `role_arn`, `external_id`, `credential_mode` (default `brokered_call`), `allowed_identity_types` (default `["github_actions"]`), `max_session_duration` (default 3600), `require_approval` (default false), `slack_webhook_url`, `free_tier_limit` (default 1000), `created_at`, `updated_at`, `metadata` (JSON string, default `{}`).

`allowed_identity_types` is loaded and not checked against the request's `identity_type` in `create_credentials`.

## Security model

### Identities

`IdentityType` in `src/models.py`:

| Value | Verifier | Source identity string |
| --- | --- | --- |
| `github_actions` | GitHub Actions OIDC JWT | `github_actions:<repository>:<actor>` |
| `kubernetes` | OIDC JWT for `metadata.issuer_url` | `kubernetes:<namespace>:<service_account>` |
| `sandbox_jwt` | JWT tied to `metadata.parent_session_id` | `sandbox:<parent_session_id>:<sandbox_id>` |
| `laptop_agent` | Token from `LaptopAuthenticator` | `laptop_agent:<github_username>` |

`LaptopAuthenticator.TOKEN_TTL` is 300 seconds. The GitHub login helper builds `https://api.github.com/login/oauth/authorize` and keeps exchange state in process memory.

OIDC discovery is implemented in `src/auth/oidc.py` (SSRF checks live there). This document does not restate behavior that file was not executed to demonstrate.

### AssumeRole

Customer trust is the role in `examples/customer-onboarding.yaml`: principal `arn:aws:iam::<AssumeBoundAccountId>:root`, condition `sts:ExternalId` equal to the parameter `ExternalId` (minimum length 32). The attached policy is a `Deny` on `*` plus `sts:GetCallerIdentity`, `iam:GetUser`, and `iam:GetRole`. Session permissions come from the compiled session policy, not from that deny.

`PolicyCompiler.add_default_deny` exists and is not called from `assume_role`.

### Approvals

`approval_id` is `token_urlsafe(32)`. Status moves `pending` → `approved` or `denied`. `check_approval` hashes the policy summary and compares it to `request_hash`. Expiry is 300 seconds. Slack delivery is a webhook POST (`src/approvals/approval_manager.py`) with tenant name, a truncated session id, action count, resource count, approval id, and request hash. Failures are swallowed. There are no Slack interactive buttons in that payload.

### Quotas

`QuotaManager` stores one row per tenant, period `YYYY-MM`. A new month resets the counter. The first call in a period stores `call_count: 1` and `limit: tenant.free_tier_limit`. Further calls increment until `call_count >= limit`.

The website's marketed monthly operation caps (`max_operations_per_month` on the landing page and in the Stripe webhook handler) are not what `QuotaManager` reads.

## Audit chain

`AuditLogger.GENESIS_HASH` is 64 zero characters.

Each entry stores `previous_hash` and `entry_hash`. The chain hash is SHA-256 of `previous_hash` concatenated with the SHA-256 of canonical JSON (`sort_keys=True`, compact separators) of the entry fields. `verify_chain` walks `tenant-timestamp-index` in ascending order and recomputes that hash.

`create_checkpoint` takes the latest entries (default 100), signs `json.dumps(checkpoint_data, sort_keys=True)` with KMS `RSASSA_PKCS1_V1_5_SHA_256`, and writes `checkpoints/<tenant_id>/<checkpoint_id>.json` to the audit bucket. `src/audit_checkpoint.py` is the stream handler (`AuditCheckpointHandler` in the template, batch size 100, maximum batching window 60 seconds).

`src/audit/verifier.py` is the offline checker. It is not invoked by the API.

## Threat model

The controls below are the ones the code attempts. Gaps that are visible in the same code are listed with them.

| Threat | What the code does |
| --- | --- |
| Long-lived keys in the agent | Mint mode returns STS credentials scoped by the session policy and `ExternalId`. Brokered mode's HTTP response omits keys. See the `/v1/actions` caveat above: the proxy path requires credentials the broker does not store for that mode |
| Caller-supplied IAM JSON | The compiler accepts structured actions, resources, and TTL only |
| ARN injection | `${` and `#{` rejected in ARNs and in brokered parameter strings |
| Broad wildcards | Resource segment `*` and more than one `*` rejected |
| Confused deputy across tenants | `ExternalId` on `AssumeRole`, unique per tenant when the customer template is used |
| Forged GitHub or Kubernetes identity | JWT verification in `src/auth/oidc.py` |
| Approval reused for a different policy | `request_hash` checked against the policy summary |
| Quiet audit edits | Hash chain plus KMS-signed checkpoint objects |
| Approval endpoint abuse | `/v1/approvals/...` does not authenticate the caller. `approval_id` is an unguessable token if it stays secret |
| Public Function URL | `AuthType: NONE`. Anyone who can reach the URL can call the routes |

## Website routes

Next.js pages: `/`, `/signup`, `/login`, `/dashboard`, `/demo`.

API routes under `website/src/pages/api/`:

| Route | Methods | Behavior in the committed handler |
| --- | --- | --- |
| `/api/auth/signup` | POST | `name`, `email`, `password`. Calls `checkRateLimit` (5 per 15 minutes per IP). Creates a customer at tier `free`, sets a `session_id` cookie, returns `csrf_token` |
| `/api/auth/login` | POST | Email and password. Session cookie and `csrf_token` |
| `/api/auth/logout` | | Clears the session |
| `/api/auth/me` | | Current customer |
| `/api/auth/request-reset` | | Password reset request. No page in `website/src/pages/` calls it |
| `/api/auth/reset-password` | | Reset. No matching page |
| `/api/dashboard/tenant` | GET, PUT | GET returns the tenant. PUT accepts `aws_account_id`, `role_arn`, `identity_issuers` and, if none exists, creates a tenant with `max_agents: 3` and `max_operations_per_month: 10000` |
| `/api/dashboard/api-keys` | GET, POST, DELETE | POST body `{name}` returns `api_key` once. DELETE body `{api_key_id}` revokes |
| `/api/billing/checkout` | POST | Auth required. `tier` must be `"team"`. Returns `{url}` from Stripe Checkout. Success and cancel URLs use `NEXT_PUBLIC_BASE_URL` or `http://localhost:3000` |
| `/api/billing/portal` | POST | Requires `customer.stripe_customer_id`. Returns `{url}` |
| `/api/webhooks/stripe` | POST | Raw body, `stripe-signature`. Idempotent via webhook event id. Handles `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted` |

Those handlers import `website/src/lib/*` (`db`, `auth`, `stripe`, `middleware`, `sessions`, `rateLimit`, `apiKeys`, `webhookEvents`, `validateSecrets`). That directory is not in the git tree: the root `.gitignore` rule `lib/` ignores `website/src/lib/`. `WEBSITE_SUMMARY.md` shows a `TIERS` object with free (3 agents, 10000 operations), team (`$49`, 25 agents, 1000000 operations, `process.env.STRIPE_TEAM_PRICE_ID`), and enterprise (unlimited, no price id). `DEPLOY.md` names the price variable `STRIPE_PRICE_ID_TEAM` instead. The committed checkout code only references `NEXT_PUBLIC_BASE_URL` directly.

The landing page (`website/src/pages/index.tsx`) also lists Enterprise features (SSO and SAML, dedicated support, custom SLA). No SAML implementation is in the committed source.

## CLI and MCP

`cli/assumebound` prints `json.dumps` of the parsed HTTP body. It does not pretty-print errors beyond `HTTP Error:` plus the response text. Commands: `assume-role`, `call`, `approve`, `deny`, `export`, `quota`. Global flag `--api-url` is required. Paths match the `/v1/...` routes above.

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

`examples/github-actions.yaml` posts to `${ASSUMEBOUND_API_URL}/assume-role`. The Lambda handler does not register `/assume-role`. The implemented path is `/v1/credentials`.
