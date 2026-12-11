<p align="center">
  <img src="assets/logo.svg" alt="AssumeBound" width="120" height="120">
</p>

<h1 align="center">AssumeBound</h1>

<p align="center">An AWS credential broker API for AI agents: short-lived, scoped access instead of long-lived keys.</p>

AssumeBound is the broker an agent calls when it needs AWS. The agent proves who it is (GitHub Actions OIDC, a Kubernetes service-account token, a sandbox JWT, or a laptop login), asks for a structured set of actions and ARNs, and receives a session. A customer IAM role trusts only the AssumeBound account, and only with that tenant's external ID. STS issues a session of 15 minutes to 12 hours with an inline session policy compiled from that request.

It is for teams running agents, CI jobs, or MCP clients against a real AWS account who do not want those workloads to hold IAM user keys. Long-lived keys leak through prompts, logs, and process memory, and CloudTrail then shows the key rather than which agent made the call. AssumeBound keeps the trust relationship in the customer's account and records each session in a hash-chained audit log.

Two delivery modes exist on the tenant. `mint_credentials` returns the STS keys to the caller. `brokered_call` (the default) stores those keys on the session and omits them from the `POST /v1/credentials` response. `POST /v1/actions` uses the stored keys. See [docs/TECHNICAL.md](docs/TECHNICAL.md).

## Key features

- **Scoped STS sessions.** `AssumeRole` with the tenant external ID, an inline session policy, and `SourceIdentity` (truncated to 64 characters). TTL is 900–43200 seconds.
- **Structured policies, not raw IAM JSON.** The compiler allowlists services, rejects `${` and `#{` in ARNs, and rejects unsafe wildcards. Maximum compiled policy size is 2048 bytes.
- **Four identity types.** `github_actions`, `kubernetes` (needs `metadata.issuer_url`), `sandbox_jwt` (needs `metadata.parent_session_id`), `laptop_agent` (GitHub login helper, token TTL 300 seconds).
- **Per-tenant external ID.** The customer role in `examples/customer-onboarding.yaml` requires `sts:ExternalId` (minimum 32 characters).
- **Slack approval webhook.** If `require_approval` is set, the API stores a pending approval for 300 seconds and, when `slack_webhook_url` is set, POSTs a Slack message. Approve and deny are API calls. The Slack payload has no buttons.
- **Hash-chained audit log.** Each row stores `previous_hash` and `entry_hash`. A stream-triggered Lambda signs checkpoints with KMS (`RSASSA_PKCS1_V1_5_SHA_256`) and writes them to S3. `GET /v1/audit/export` writes a date-range export to the same bucket.
- **CLI.** `cli/assumebound` calls the `/v1` routes and prints the JSON body.
- **MCP server.** `mcp/server.py` exposes `grant_access` and `brokered_action` over stdio. It reads `ASSUMEBOUND_API_URL`.

The Function URL is `AuthType: NONE`. These routes do not check an `Authorization` header.

## System architecture

<p align="center">
  <img src="assets/architecture.png" alt="AssumeBound system architecture">
</p>

<p align="center"><em>Figure 1: AssumeBound system architecture</em></p>

**Onboarding**

- **1 · Sign up:** the account owner signs up on the website so AssumeBound has an account for them.
- **2 · API key:** the website returns a new API key to the owner so they can copy it once.
- **3 · Save tenant:** the website saves the AWS connection so later requests know which account to use.

**Requesting access**

- **4 · Identity token:** the agent sends its signed identity token to the API to ask for credentials.
- **5 · Tenant data:** the API reads the saved account settings so it knows which role it may use.
- **6 · Ask approval:** the API sends Slack a notice so a person can decide before access is granted.
- **7 · Approve or deny:** the caller sends the API a yes or no so the request can proceed or stop.

**Audit**

- **8 · Audit stream:** saved audit records stream to the checkpoint worker so the log can be sealed.
- **9 · KMS sign:** the checkpoint worker sends the checkpoint to KMS so a signature can prove it was not changed.
- **10 · Store checkpoint:** the signed checkpoint is stored so the audit trail can be kept.

**Using AWS**

- **11 · AssumeRole:** the API asks STS to assume the customer's role for this one request.
- **12 · Session policy:** STS attaches a session policy so the role can do only what was asked.
- **13 · Brokered call:** the API makes the AWS call on the agent's behalf, and the keys stay with the broker.
- **14 · Mint creds:** the API returns short-lived keys to the caller when the account is set to hand keys out.

The full details are in [docs/TECHNICAL.md](docs/TECHNICAL.md).

## Tech stack

| Group | What the repo uses |
| --- | --- |
| Backend | Python 3.12, AWS Lambda Powertools, Pydantic, boto3, PyJWT, `python-jose`, `cryptography`, `requests` |
| Infrastructure | AWS SAM / CloudFormation (`template.yaml`). Lambda (arm64, 512 MB, 30 s), Function URL, DynamoDB, S3, KMS, STS, IAM. Audit stream on `assumebound-audit-log` |
| Website | Next.js 14, React 18, TypeScript, Tailwind CSS. Deploy target in `DEPLOY.md` is Vercel (`website/vercel.json`) |
| Tooling | CLI (`cli/assumebound`), MCP server (`mcp` Python package, stdio), customer CloudFormation (`examples/customer-onboarding.yaml`), GitHub Actions example (`examples/github-actions.yaml`) |
| Testing | pytest, pytest-cov, pytest-mock, moto, freezegun (`requirements-dev.txt`, `pytest.ini`) |

## Setup

### Prerequisites

- AWS CLI configured for the account that will host the broker
- AWS SAM CLI
- Python 3.12 and pip
- Node.js 18+ and npm, if you run the website

`template.yaml` has one parameter, `LaptopSigningKey` (`NoEcho`, at least 16 characters). It signs laptop-agent JWTs. Table names are fixed in the template. `sam deploy --guided` asks for that parameter along with the stack name, region, and IAM role.

### Clone

```bash
git clone https://github.com/ritvikindupuri/assumebound.git
cd assumebound
```

### Backend

```bash
sam validate --lint
sam build
sam deploy --guided
```

`sam deploy --guided` asks for the stack name, region, `LaptopSigningKey`, and whether to create the IAM role and the Function URL. The template outputs are `ApiUrl`, `AuditBucketName`, `KmsKeyId`, and `AuditEncryptionKeyId`:

```bash
aws cloudformation describe-stacks \
  --stack-name assumebound \
  --query 'Stacks[0].Outputs'
```

Lambda environment variables set by the template:

| Name | Value |
| --- | --- |
| `TENANTS_TABLE` | `assumebound-tenants` |
| `SESSIONS_TABLE` | `assumebound-sessions` |
| `AUDIT_LOG_TABLE` | `assumebound-audit-log` |
| `AUDIT_BUCKET` | `assumebound-audit-${AWS::AccountId}` |
| `APPROVALS_TABLE` | `assumebound-approvals` |
| `LAPTOP_EXCHANGES_TABLE` | `assumebound-laptop-exchanges` |
| `KMS_KEY_ID` | RSA_2048 `SIGN_VERIFY` key used for checkpoint `Sign` |
| `S3_KMS_KEY_ID` | symmetric key used for S3 SSE-KMS |
| `LAPTOP_SIGNING_KEY` | the `LaptopSigningKey` parameter |
| `POWERTOOLS_SERVICE_NAME` | `assumebound` |
| `LOG_LEVEL` | `INFO` |

Health check (the timestamp is generated at request time):

```bash
curl "$API_URL/v1/health"
```

```json
{"status": "healthy", "timestamp": "<utc iso8601>"}
```

### Customer IAM role

Deploy `examples/customer-onboarding.yaml` in the account the agents should touch. Parameters: `AssumeBoundAccountId` (12 digits), `ExternalId` (at least 32 characters, `NoEcho`), `TenantName` (default `MyOrganization`), `AllowedServices` (default `s3,dynamodb`; the template does not attach those services — the policy is a deny-all plus a small read allow, and session scope comes from AssumeBound).

```bash
aws cloudformation create-stack \
  --stack-name assumebound-customer-role \
  --template-body file://examples/customer-onboarding.yaml \
  --parameters \
    ParameterKey=AssumeBoundAccountId,ParameterValue=123456789012 \
    ParameterKey=ExternalId,ParameterValue="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" \
    ParameterKey=TenantName,ParameterValue=acme-co \
    ParameterKey=AllowedServices,ParameterValue=s3,dynamodb \
  --capabilities CAPABILITY_NAMED_IAM
```

Register the role ARN and the same external ID on the tenant row (`assumebound-tenants`) or with `PUT /api/dashboard/tenant` once the website library is available. The dashboard CloudFormation button points at `https://assumebound-templates.s3.amazonaws.com/customer-onboarding.yaml`, which is not published by `template.yaml`.

### Website

```bash
cd website
npm install
npm run dev
```

Pages import `website/src/lib/*` (auth, DynamoDB, cookie sessions, CSRF, rate limits, tokens, email). `.gitignore` ignores only `/lib/` and `/lib64/` at the repository root, so `website/src/lib` is committed. `npm run build` succeeds. `website/src/instrumentation.ts` imports `./lib/validateSecrets` on the Node.js runtime; that function returns during `next build`.

Environment variables referenced by committed website files:

| Name | Where |
| --- | --- |
| `NEXT_RUNTIME` | `website/src/instrumentation.ts` (set by Next.js) |
| `NODE_ENV`, `NEXT_PUBLIC_APP_URL` | `website/vercel.json` |

[DEPLOY.md](DEPLOY.md) additionally lists, for a Vercel project whose root directory is `website/`: `JWT_SECRET`, `API_KEY_SECRET`, `CSRF_SECRET`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `CUSTOMERS_TABLE`, `API_KEYS_TABLE`, `TENANTS_TABLE`, `RATE_LIMIT_TABLE`, `VERIFICATION_TOKENS_TABLE`, `SESSIONS_TABLE`, `EMAIL_PROVIDER`, `FROM_EMAIL`, `NEXT_PUBLIC_API_URL`.

`DEPLOY.md` describes a Vercel OIDC role so the site can call AWS without long-lived keys. This repository does not include that IAM document. `DEPLOY.md` also shows `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` as website environment variables.

Generate secrets the way `DEPLOY.md` does:

```bash
node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"
```

### CLI

`cli/assumebound` uses the Python `requests` package (`src/requirements.txt`).

```bash
chmod +x cli/assumebound
pip install -r src/requirements.txt
./cli/assumebound --help
```

`--api-url` is required on every command.

### MCP server

```bash
pip install -r mcp/requirements.txt
ASSUMEBOUND_API_URL=https://example.lambda-url.us-east-1.on.aws/ python3 mcp/server.py
```

The process speaks MCP over stdin/stdout. Point the client at `python3` and `mcp/server.py`, and set `ASSUMEBOUND_API_URL`. No other variable is read.

### Tests

```bash
pip install -r requirements-dev.txt
pytest
```

`pytest.ini` adds `-v`, coverage of `src`, and `term-missing` plus HTML reports. The run recorded for this tree is in [docs/RESULTS.md](docs/RESULTS.md): **35 passed**, coverage **80%**.

## Usage guide

The website steps use the site from [Setup](#setup). The CLI steps use `python3 cli/assumebound`.

### Quick start

1. Click **Get started**, create the account, and you land on the dashboard.
2. If **External ID** is on the page, click **Copy**, then click **🚀 Launch Stack in AWS**.
3. Run `assume-role` with your API URL and identity token. Copy the `session_id`. The keys are not in that output.
4. If Slack shows **Credential Access Request**, run `approve` with a different person's token, then run `assume-role` again with `--approval-token`.
5. Run `call` with the session id. You should see the AWS result. The keys stay on the broker.

### Create an account

**What this does:** Makes your login and opens the dashboard.

1. On the home page, click **Get started**.
2. Type your name in **Full name**.
3. Type your email in **Email address**.
4. Type a password of at least 8 characters in **Password (min 8 characters)**.
5. Click **Create account**. While it sends, the label changes to **Creating account...**.
6. You should land on `/dashboard`. The header reads **AssumeBound Dashboard**, and your email sits next to **Logout**.
7. Click **Logout** when you want to leave.

### Sign in

**What this does:** Opens the dashboard for an account you already created.

1. On the home page, click **Login**.
2. Type your email in **Email address**.
3. Type your password in **Password**.
4. Click **Sign in**. While it sends, the label changes to **Signing in...**.
5. You should land on `/dashboard` and see your email next to **Logout**.

### Connect your AWS account

**What this does:** Shows the external ID and opens AWS CloudFormation so you can create the role the broker assumes.

1. Open `/dashboard`.
2. Wait until **AssumeBound Dashboard** appears. A full-page **Loading...** means the page is still fetching.
3. Look at the **AWS Configuration** card.
4. If the card says `Loading configuration...`, stop here. This page has no button that creates the connection. See [Troubleshooting](#troubleshooting).
5. Click **Copy** next to **External ID**.
6. Click **🚀 Launch Stack in AWS**. A new tab opens the CloudFormation review page with that external ID filled in.
7. On the AWS page, click **Create stack**.
8. Return to the dashboard.
9. Look at **Role ARN**. The box shows the saved value. When it is empty, the example text is `arn:aws:iam::123456789012:role/AssumeBound-Role`. Typing in the box does nothing, and there is no Save button.

### Create an API key

**What this does:** Creates a dashboard key, shows it once, and does not pass that key to the CLI or the MCP server.

1. On the dashboard, find the **API Keys** card.
2. Type a name in **Key name (e.g., Production CI/CD)**.
3. Click **Create Key**. The button stays disabled until the name box has text.
4. Copy the key from the yellow box. The box says **Save this API key - it won't be shown again**.
5. Look at the list under the form. The new row shows the name, **Created:** and today's date, and a green **Active** label.

### Get credentials for an agent

**What this does:** Sends the caller's token and the AWS actions it is asking for.

1. From the repository root, set `API_URL` to the API URL from [Setup](#setup):

```bash
export API_URL="https://your-api-url"
```

2. Set `IDENTITY_TOKEN` to the token that proves who the caller is. For a GitHub Actions job, use the token GitHub Actions issues for that job:

```bash
export IDENTITY_TOKEN="the-github-actions-token"
```

3. Run:

```bash
python3 cli/assumebound --api-url "$API_URL" assume-role \
  --tenant-id acme-co \
  --token "$IDENTITY_TOKEN" \
  --identity-type github_actions \
  --actions '[{"service":"s3","actions":["GetObject"]}]' \
  --resources '[{"resource_type":"bucket","arns":["arn:aws:s3:::my-bucket/*"]}]' \
  --ttl 3600
```

4. You should see a session id and no keys:

```json
{
  "session_id": "<id>",
  "expires_at": "<time>",
  "credential_mode": "brokered_call"
}
```

5. Copy `session_id`. The broker stored the keys for the later `call` command.
6. If the tenant requires approval, you see this instead. Copy `approval_id` and continue in the next section:

```json
{
  "status": "approval_required",
  "approval_id": "<id>",
  "expires_at": "<time>"
}
```

### Approve or deny a request

**What this does:** Records a yes or no from a different person. Slack only displays the request, and the message has no Approve or Deny button.

1. Open the Slack channel that receives the webhook.
2. Find the message whose header is **Credential Access Request**.
3. Copy the **Approval ID** in that message.
4. Put that id, and a token for a different person, in the shell:

```bash
export APPROVAL_ID="the-approval-id"
export APPROVER_TOKEN="the-approver-identity-token"
```

5. Run `approve`. `--identity-type` defaults to `laptop_agent`:

```bash
python3 cli/assumebound --api-url "$API_URL" approve \
  --approval-id "$APPROVAL_ID" \
  --token "$APPROVER_TOKEN" \
  --identity-type laptop_agent
```

6. You should see `"status": "approved"` and `"responded_by"` set to that person's identity, such as `laptop_agent:octocat`.
7. To refuse the request, run `deny` with the same flags:

```bash
python3 cli/assumebound --api-url "$API_URL" deny \
  --approval-id "$APPROVAL_ID" \
  --token "$APPROVER_TOKEN" \
  --identity-type laptop_agent
```

8. You should see `"status": "denied"` and `"responded_by"` set to that same identity.
9. Run `assume-role` again with the same actions and `--approval-token`:

```bash
python3 cli/assumebound --api-url "$API_URL" assume-role \
  --tenant-id acme-co \
  --token "$IDENTITY_TOKEN" \
  --identity-type github_actions \
  --actions '[{"service":"s3","actions":["GetObject"]}]' \
  --resources '[{"resource_type":"bucket","arns":["arn:aws:s3:::my-bucket/*"]}]' \
  --ttl 3600 \
  --approval-token "$APPROVAL_ID"
```

10. You should see a new `session_id`, an `expires_at`, and `"credential_mode": "brokered_call"`.

### Use the CLI

**What this does:** Sends one AWS API call through the broker. It needs a session id.

1. Set the session id:

```bash
export SESSION_ID="the-session-id"
```

2. Run:

```bash
python3 cli/assumebound --api-url "$API_URL" call \
  --session-id "$SESSION_ID" \
  --service s3 \
  --action GetObject \
  --parameters '{"Bucket":"my-bucket","Key":"object"}'
```

3. You should see `{"result": ...}` with the AWS response. `ResponseMetadata` is not included.
4. If that session id is not saved, you should see `HTTP Error:` and `{"error": "Session not found"}`.
5. Run `python3 cli/assumebound --help` to list the commands. They are `assume-role`, `call`, `approve`, `deny`, and `export`. Every command needs `--api-url`.

### Use the MCP server

**What this does:** Lets an MCP client ask for a session and send one AWS call, through the same broker routes as the CLI.

1. Set `ASSUMEBOUND_API_URL` to the API URL from [Setup](#setup):

```bash
export ASSUMEBOUND_API_URL="$API_URL"
```

2. Start the server from the repository root:

```bash
ASSUMEBOUND_API_URL="$API_URL" python3 mcp/server.py
```

3. You should see the process stay open and print nothing. A client talks to it on standard input.
4. Call the tool `grant_access` with `tenant_id`, `identity_token`, `actions`, and `resources`.
5. If the broker asks for approval, the tool text starts with `⏳ Approval required` and includes `Approval ID:`.
6. A saved session starts with `✅ Access granted` and includes `Session ID:` and `Mode:`. `Mode:` is `brokered_call` for a new tenant. The tool does not print the keys.
7. Call the tool `brokered_action` with `session_id`, `service`, `action`, and `parameters`.
8. A completed call starts with `✅ Call successful` and prints the AWS result. A failed call starts with `❌ HTTP Error:`.

### Export the audit log

**What this does:** Writes the audit log for a date range to the audit bucket and prints the file path.

1. Run:

```bash
python3 cli/assumebound --api-url "$API_URL" export \
  --tenant-id acme-co \
  --start-date 2026-01-01T00:00:00 \
  --end-date 2026-12-31T00:00:00
```

2. When the file is written, you should see:

```json
{
  "export_path": "s3://<audit-bucket>/exports/acme-co/<id>.json",
  "tenant_id": "acme-co",
  "start_date": "2026-01-01T00:00:00",
  "end_date": "2026-12-31T00:00:00"
}
```

3. If the API cannot write the file, you should see `HTTP Error:` and `{"error": "Internal server error"}`.

### Troubleshooting

- The **AWS Configuration** card says `Loading configuration...` when there is no tenant row. No button on the dashboard creates one. `PUT /api/dashboard/tenant` accepts `aws_account_id`, `role_arn`, and `identity_issuers`. The page never calls it. Field list: [docs/TECHNICAL.md](docs/TECHNICAL.md).
- The dashboard has no switch for approval. The broker asks only when the tenant row has `require_approval` set. [docs/TECHNICAL.md](docs/TECHNICAL.md).
- **🚀 Launch Stack in AWS** opens CloudFormation with `https://assumebound-templates.s3.amazonaws.com/customer-onboarding.yaml`. This repository does not publish that file. The template in the repo is [examples/customer-onboarding.yaml](examples/customer-onboarding.yaml).
- The yellow API key is for the dashboard only. `cli/assumebound` and `mcp/server.py` do not send it, and `POST /v1/credentials` does not check it.
- A missing tenant prints `{"error": "Tenant not found: acme-co"}`. A bad GitHub Actions token prints `Invalid token: ...`. AWS rejecting the role prints `AssumeRole failed: ...`.
- A fourth session that has not expired prints `{"error": "Tier limit exceeded: maximum concurrent agents reached"}`. The limit is `max_agents` on the tenant, and it defaults to 3.
- `approve` and `deny` need a different person's token, and that identity must be on the tenant's approver list. Otherwise the CLI prints `Approver is not authorized for this tenant`. The dashboard has no field for that list. [docs/TECHNICAL.md](docs/TECHNICAL.md).
- Repeating `assume-role` with a different policy and the same `--approval-token` prints `Request hash mismatch`.
- `call` on a mint-mode session prints `Session not configured for brokered calls`.
- There is no password-reset page and no **Forgot password** link. `POST /api/auth/request-reset` and `POST /api/auth/reset-password` exist. The request route always answers success.
- Signing up again with the same email shows a red box: `Email already registered`. A wrong login shows a red box: `Invalid credentials`.
- `/demo` has two buttons, **❌ Without AssumeBound** and **✅ With AssumeBound**. It does not call the API. The home page has no link to it.
- [examples/github-actions.yaml](examples/github-actions.yaml) posts to `/v1/credentials` and then `/v1/actions`. `/assume-role` and `/brokered-call` are aliases of those paths.

## Results and technical docs

[docs/RESULTS.md](docs/RESULTS.md) is the pytest run: **35 passed**, **80%** coverage of `src` (1471 statements, 292 missed), plus the secret-scan conclusion already written in [SECRET_SCAN_REPORT.md](SECRET_SCAN_REPORT.md).

[docs/TECHNICAL.md](docs/TECHNICAL.md) is the `/v1` reference, DynamoDB tables, identity and AssumeRole behavior, the audit hash, and the threat model. [docs/assumebound_Technical_Documentation.pdf](docs/assumebound_Technical_Documentation.pdf) is the longer technical document (API, tenant model, policy compiler, approvals, audit log, deployment, and the known defects at the documented revision).

Further deploy notes are in [DEPLOY.md](DEPLOY.md) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Security notes that predate this README are in [docs/SECURITY.md](docs/SECURITY.md).

## Contributing

Open an issue or a pull request on this repository. AssumeBound is free to run; it does not sell a hosted service. Run `pytest` from the repo root before sending a change that touches `src/`.

## License

AssumeBound is released under the MIT License. The full text is [LICENSE](LICENSE).
