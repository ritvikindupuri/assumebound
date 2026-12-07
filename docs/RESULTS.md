# AssumeBound test results

Recorded from a local run of the suite in this repository. No load-test, cost, or latency numbers are included, because this run did not measure them.

## Command

```bash
python3 -m pytest -v --tb=line --cov=src --cov-report=term-missing
```

Dependencies installed first: `pytest`, `pytest-cov`, `pytest-mock`, `moto` (DynamoDB, S3, KMS, STS, IAM extras), `boto3`, `pydantic`, `aws-lambda-powertools`, `cryptography`, `pyjwt`, `requests`, `python-jose`, `freezegun`. The repo's declared set is `requirements-dev.txt`.

## Summary

```
================== 4 failed, 34 passed, 61 warnings in 3.03s ===================
```

38 tests collected. 34 passed. 4 failed. Coverage of `src` was **48%** (1166 statements, 606 missed). HTML coverage was written to `htmlcov/` (gitignored).

Warnings are `DeprecationWarning` for `datetime.utcnow()` in `src/` and the integration fixtures.

## Failures

All four failures are in `tests/unit/test_billing.py`. Each is decorated with `@patch("src.api....")` and fails before the body runs:

```
AttributeError: module 'src' has no attribute 'api'
```

| Test | Error |
| --- | --- |
| `test_tier_limit_enforcement_free` | `AttributeError: module 'src' has no attribute 'api'` |
| `test_tier_limit_enforcement_team` | same |
| `test_assume_role_respects_tier_limit` | same |
| `test_assume_role_allows_under_tier_limit` | same |

`src/` has no `__init__.py`. The patch lookup does not resolve the `api` submodule.

## Passed tests

**Integration** (`tests/integration/test_full_flow.py`), moto-backed:

- `test_assume_role_flow`
- `test_audit_log_chain`
- `test_quota_enforcement`
- `test_approval_flow`

**Billing** (`tests/unit/test_billing.py`):

- `test_stripe_webhook_subscription_created`
- `test_stripe_webhook_subscription_updated`
- `test_stripe_webhook_subscription_deleted`
- `test_tier_config_free`
- `test_tier_config_team`
- `test_tier_upgrade_flow`
- `test_tier_downgrade_flow`

**Crypto** (`tests/unit/test_crypto.py`), 9/9 passed:

- `test_compute_hash`
- `test_compute_chain_hash`
- `test_generate_secure_token`
- `test_verify_hash`
- `test_sanitize_arn_valid`
- `test_sanitize_arn_injection`
- `test_sanitize_arn_invalid_format`
- `test_validate_action_valid`
- `test_validate_action_invalid`

**Policy compiler** (`tests/unit/test_policy_compiler.py`), 9/9 passed:

- `test_compile_simple_policy`
- `test_compile_multiple_actions_resources`
- `test_validate_ttl_too_short`
- `test_validate_ttl_too_long`
- `test_validate_service_not_allowed`
- `test_validate_arn_injection`
- `test_validate_unsafe_wildcard`
- `test_safe_wildcard_allowed`
- `test_compute_policy_hash`

**Tenant isolation** (`tests/unit/test_tenant_isolation.py`), 5/5 passed:

- `test_customer_cannot_access_other_customer_sessions`
- `test_customer_cannot_list_other_customer_api_keys`
- `test_tenant_cannot_view_other_tenant_audit_logs`
- `test_tenant_config_isolated`
- `test_session_customer_id_isolation`

## Coverage by module

```
Name                                Stmts   Miss  Cover
-----------------------------------------------------------------
src/api.py                            180    163     9%
src/approvals/__init__.py               2      0   100%
src/approvals/approval_manager.py      97     40    59%
src/audit/__init__.py                   3      0   100%
src/audit/audit_log.py                120     52    57%
src/audit/verifier.py                  38     29    24%
src/audit_checkpoint.py                38     38     0%
src/auth/__init__.py                    5      0   100%
src/auth/identity.py                   46     36    22%
src/auth/laptop.py                     55     40    27%
src/auth/oidc.py                      120    103    14%
src/auth/sandbox.py                    35     26    26%
src/broker/__init__.py                  3      0   100%
src/broker/credential_broker.py        56     30    46%
src/broker/policy_compiler.py          86     29    66%
src/models.py                         140      3    98%
src/quota/__init__.py                   2      0   100%
src/quota/quota_manager.py             54     13    76%
src/utils/__init__.py                   4      0   100%
src/utils/config.py                    26      4    85%
src/utils/crypto.py                    32      0   100%
src/utils/exceptions.py                24      0   100%
-----------------------------------------------------------------
TOTAL                                1166    606    48%
```

`src/utils/crypto.py` is fully covered. `src/api.py` and `src/audit_checkpoint.py` are effectively untested by this run.

## Secret scan

`SECRET_SCAN_REPORT.md` (dated 2026-12-05) records a manual pattern scan of the repo. Its conclusion is **SAFE TO MAKE PUBLIC**: no real AWS credentials, Stripe live keys, GitHub tokens, Slack tokens, private keys, or committed `.env` files. The only access-key-shaped strings it calls out are the AWS documentation example `AKIAIOSFODNN7EXAMPLE` on the marketing and `/demo` pages.

This test run did not repeat that scan.

## SAM template

`sam` is not installed in the environment that ran pytest, so `sam validate --lint` was not executed here. `template.yaml` is the SAM template described in [DEPLOY.md](../DEPLOY.md).
