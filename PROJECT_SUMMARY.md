# AssumeBound

AssumeBound brokers short-lived AWS access for AI agents. This file matches the code on this branch. The longer walkthrough is [README.md](README.md). [docs/TECHNICAL.md](docs/TECHNICAL.md) is the route reference. [docs/assumebound_Technical_Documentation.pdf](docs/assumebound_Technical_Documentation.pdf) was not regenerated with these fixes.

## What the API does

- `POST /v1/credentials` (alias `POST /assume-role`) verifies one of four identities, compiles a session policy, and calls STS `AssumeRole`. The session row stores the STS keys, the compiled policy, a numeric `created_at`, and a sandbox signing key. `mint_credentials` returns the keys. `brokered_call` does not.
- `POST /v1/actions` (alias `POST /brokered-call`) runs the AWS call with the stored keys when the action is in the session policy. `PutObject` and `put_object` match.
- `POST /v1/approvals/{id}/approve` and `/deny` (aliases `/approve/{id}` and `/deny/{id}`) require a verified identity that is on `tenant.approvers` and is not the requester. The approval hash is the compiled policy hash. A match can be used once. Lifetime is 300 seconds.
- `POST /v1/auth/laptop/start` and `/v1/auth/laptop/exchange` mint a 5-minute laptop JWT signed with `LAPTOP_SIGNING_KEY`.
- `POST /v1/sandbox/tokens` mints a sandbox JWT from a parent session. The HMAC key stays on the parent row.
- Kubernetes issuers must be `https`, registered on the tenant (`oidc_issuers` or `identity_issuers`), and must not be private or loopback.
- Audit entries form a hash chain. The verifier accepts integer, DynamoDB `Decimal`, and numeric-string timestamps. Checkpoints are signed with KMS `Sign` (`RSASSA_PKCS1_V1_5_SHA_256`) on an RSA_2048 key. S3 objects use a separate symmetric key. The stream handler signs when the stored entry count crosses a multiple of 100.

## What it does not do

- No monthly call quota. The quotas table and `src/quota` were removed on main. `Config.RATE_LIMIT_WINDOW` and `Config.RATE_LIMIT_MAX_REQUESTS` are unused, so there is no broker-wide per-minute throttle.
- The website limits signup and login to 5 attempts per 15 minutes and password reset to 3 per 15 minutes. Those checks allow the request if the rate-limit table call fails.
- Concurrent sessions are capped by `metadata.max_agents` (default 3) at issuance.
- Pydantic models still use v1 validators. They run on Pydantic v2 and emit deprecation warnings.
- `docs/SECURITY.md` and `docs/DEPLOYMENT.md` describe the authenticated approval flow and the two KMS keys. `docs/assumebound_Technical_Documentation.pdf` was not regenerated.

## Tests and website

`python3 -m pytest` runs **35 tests**, all passing, at **80%** coverage of `src/` (1471 statements, 292 missed). Moto covers GitHub, Kubernetes, sandbox, and laptop issuance, a brokered `GetObject`, policy denial, approval authorization, audit export verification, and an RSA checkpoint.

`cd website && npm run build` succeeds. `website/src/lib` is in git. Login and the dashboard were not exercised against DynamoDB.
