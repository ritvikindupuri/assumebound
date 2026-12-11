# AssumeBound test results

Recorded from `python3 -m pytest` in this repository after the issuance, brokered-call, approval, identity, and audit fixes. No load-test, cost, or latency numbers are included.

## Command

```bash
python3 -m pytest
```

`pytest.ini` adds `-v`, coverage of `src`, and `term-missing` plus HTML reports. Dependencies are `requirements-dev.txt`, including `aws-xray-sdk` (Powertools tracing imports it when the API module loads).

## Summary

```
====================== 35 passed, 154 warnings in 11.17s =======================
```

35 tests collected. 35 passed. 0 failed. Coverage of `src` was **80%** (1471 statements, 292 missed). HTML coverage was written to `htmlcov/` (gitignored).

Warnings are `DeprecationWarning` for `datetime.utcnow()` and Pydantic v1-style validators in `src/models.py`.

## What the run covers

**API flows** (`tests/integration/test_flows.py`), moto-backed:

- GitHub Actions mint, including `POST /assume-role`
- Brokered `GetObject` with keys stored and omitted from the HTTP response, plus a policy denial
- Kubernetes issuance for a registered issuer, and rejection of an unregistered host and of `https://127.0.0.1`
- Sandbox token mint and child issuance
- Laptop start, GitHub exchange, and issuance
- Approval hash match, self-approval rejection, missing token, a different approver, single use, deny, and an ignored client `source_identity`
- Audit chain, S3 export verification, tamper detection, Decimal timestamps, and RSA checkpoint verification
- Stream handler checkpoint when the stored count crosses a batch boundary

**Broker** (`tests/integration/test_full_flow.py`):

- `test_assume_role_succeeds_and_brokered_call_uses_stored_keys`
- `test_audit_log_chain`
- `test_approval_matches_policy_hash_and_rejects_self_approval`

**Unit:** `tests/unit/test_crypto.py` (9), `tests/unit/test_policy_compiler.py` (10), `tests/unit/test_tenant_isolation.py` (5).

The previous run's 26 tests and 40% coverage counted a tree where `src.api` was not imported and monthly quota tests had already been removed. This run imports the API.
