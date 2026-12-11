# Deployment Guide

## Prerequisites

Before deploying AssumeBound, ensure you have:

1. **AWS Account**: A dedicated AWS account for AssumeBound deployment
2. **AWS CLI**: Version 2.x configured with admin credentials
3. **SAM CLI**: Version 1.100.0 or later
4. **Python 3.12**: For local development and testing
5. **Git**: For version control

## Installation Steps

### 1. Install AWS SAM CLI

```bash
pip install aws-sam-cli
```

Verify installation:
```bash
sam --version
```

### 2. Clone and Prepare Repository

```bash
git clone <repository-url>
cd assumebound
```

### 3. Install Dependencies (for local testing)

```bash
pip install -r requirements-dev.txt
```

### 4. Run Tests

```bash
pytest tests/ -v
```

Expected: 35 tests passing. Coverage of `src/` is 80% when `pytest.ini` is used (`python3 -m pytest` from the repository root).

### 5. Validate SAM Template

```bash
export AWS_DEFAULT_REGION=us-east-1
sam validate --lint
```

Expected output: `template.yaml is a valid SAM Template`

## Deployment to AWS

### Step 1: Build the Application

```bash
sam build
```

This packages the Lambda function and dependencies.

### Step 2: Deploy with Guided Deployment

For first-time deployment:

```bash
sam deploy --guided
```

You'll be prompted for:

- **Stack Name**: `assumebound` (recommended)
- **AWS Region**: `us-east-1` (or your preferred region)
- **LaptopSigningKey**: at least 16 random characters. This secret signs laptop-agent JWTs. It has no default
- **Confirm changes before deploy**: `Y`
- **Allow SAM CLI IAM role creation**: `Y`
- **Disable rollback**: `N`
- **ApiHandler may not have authorization defined**: `Y` (Function URL is public)
- **Save arguments to samconfig.toml**: `Y`

### Step 3: Get Deployment Outputs

After successful deployment:

```bash
aws cloudformation describe-stacks \
  --stack-name assumebound \
  --query 'Stacks[0].Outputs' \
  --output table
```

Save these values:
- **ApiUrl**: Function URL for API access
- **AuditBucketName**: S3 bucket for audit exports
- **KmsKeyId**: RSA_2048 `SIGN_VERIFY` key. Checkpoints call `kms:Sign` with `RSASSA_PKCS1_V1_5_SHA_256` on this key
- **AuditEncryptionKeyId**: symmetric key. The audit bucket and exported objects use it for SSE-KMS

`kms:Sign` cannot use the symmetric key, and S3 cannot use the RSA key as a CMK. Keep the two ids separate. `GetPublicKey` works only on `KmsKeyId`.

### Step 4: Export the RSA public key

For offline checkpoint verification:

```bash
KMS_KEY_ID=$(aws cloudformation describe-stacks \
  --stack-name assumebound \
  --query 'Stacks[0].Outputs[?OutputKey==`KmsKeyId`].OutputValue' \
  --output text)

aws kms get-public-key \
  --key-id "$KMS_KEY_ID" \
  --query PublicKey \
  --output text | base64 -d > kms-public-key.der

openssl pkey -pubin -inform DER -in kms-public-key.der -out kms-public-key.pem
```

`src/audit/verifier.py` loads that PEM and checks the hex signature with PKCS1v15 and SHA-256. The signed message is canonical JSON of `checkpoint_id`, `tenant_id`, `start_log_id`, `end_log_id`, `entry_count`, and `final_hash`.

## Customer Onboarding

### For Each New Customer/Tenant:

#### 1. Generate External ID

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Save this value - it's the shared secret between AssumeBound and the customer account.

#### 2. Get AssumeBound Account ID

```bash
ASSUMEBOUND_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo $ASSUMEBOUND_ACCOUNT_ID
```

#### 3. Provide Customer with Onboarding Template

Send the customer:
1. `examples/customer-onboarding.yaml`
2. The AssumeBound Account ID
3. The External ID

#### 4. Customer Deploys IAM Role

Customer runs in their account:

```bash
aws cloudformation deploy \
  --stack-name assumebound-customer-role \
  --template-file customer-onboarding.yaml \
  --parameter-overrides \
    AssumeBoundAccountId=<ASSUMEBOUND_ACCOUNT_ID> \
    ExternalId=<EXTERNAL_ID> \
    TenantName=<CUSTOMER_NAME> \
  --capabilities CAPABILITY_NAMED_IAM
```

#### 5. Get Customer Role ARN

Customer provides:

```bash
aws cloudformation describe-stacks \
  --stack-name assumebound-customer-role \
  --query 'Stacks[0].Outputs[?OutputKey==`RoleArn`].OutputValue' \
  --output text
```

#### 6. Register Tenant in AssumeBound

In AssumeBound account:

```bash
TENANT_ID="customer-name"
CUSTOMER_ROLE_ARN="<customer-provided-role-arn>"
EXTERNAL_ID="<generated-external-id>"

aws dynamodb put-item \
  --table-name assumebound-tenants \
  --item '{
    "tenant_id": {"S": "'$TENANT_ID'"},
    "name": {"S": "Customer Name"},
    "role_arn": {"S": "'$CUSTOMER_ROLE_ARN'"},
    "external_id": {"S": "'$EXTERNAL_ID'"},
    "credential_mode": {"S": "brokered_call"},
    "allowed_identity_types": {"L": [
      {"S": "github_actions"},
      {"S": "kubernetes"}
    ]},
    "max_session_duration": {"N": "3600"},
    "require_approval": {"BOOL": false},
    "created_at": {"S": "'$(date -u +%Y-%m-%dT%H:%M:%S)'"},
    "updated_at": {"S": "'$(date -u +%Y-%m-%dT%H:%M:%S)'"},
    "metadata": {"S": "{}"}
  }'
```

#### 7. Test Access

```bash
# Get a GitHub OIDC token (in a GitHub Actions workflow)
# Then test assume-role endpoint

curl -X POST https://<API_URL>/assume-role \
  -H "Content-Type: application/json" \
  -d '{
    "tenant_id": "'$TENANT_ID'",
    "identity_token": "<GITHUB_OIDC_TOKEN>",
    "identity_type": "github_actions",
    "policy_request": {
      "actions": [{"service": "s3", "actions": ["GetObject"]}],
      "resources": [{"resource_type": "bucket", "arns": ["arn:aws:s3:::test-bucket/*"]}],
      "ttl": 1800
    }
  }'
```

## Configuration

### Enable approvals

Set `require_approval` and a non-empty `approvers` list. Each entry is a verified source identity, such as `laptop_agent:secadmin` or `github_actions:org/repo:octocat`. An empty list rejects every approve and deny call. The identity that requested the credentials cannot approve that request, even if it is on the list.

```bash
aws dynamodb update-item \
  --table-name assumebound-tenants \
  --key '{"tenant_id": {"S": "customer-name"}}' \
  --update-expression "SET require_approval = :ra, approvers = :approvers, slack_webhook_url = :url" \
  --expression-attribute-values '{
    ":ra": {"BOOL": true},
    ":approvers": {"L": [{"S": "laptop_agent:secadmin"}]},
    ":url": {"S": "https://hooks.slack.com/services/YOUR/WEBHOOK/URL"}
  }'
```

`slack_webhook_url` is optional. When it is set, the broker POSTs the approval id and the compiled policy hash. The Slack message has no approve button. A failed webhook does not block the pending approval.

The approver calls the API with their own identity token:

```bash
curl -X POST "https://<API_URL>/v1/approvals/<APPROVAL_ID>/approve" \
  -H "Content-Type: application/json" \
  -d '{
    "identity_token": "<APPROVER_TOKEN>",
    "identity_type": "laptop_agent"
  }'
```

Deny is `POST /v1/approvals/<APPROVAL_ID>/deny` with the same body. `/approve/<id>` and `/deny/<id>` are aliases. The CLI flags are `--approval-id`, `--token`, and `--identity-type`.

The agent then repeats `POST /v1/credentials` with `approval_token` set to that approval id and the same policy. A different policy fails the hash check.

### Register a Kubernetes issuer

Put the issuer on `oidc_issuers` (or `identity_issuers`). `metadata.k8s_issuers` is not read. The URL must be `https` and must not be a private, loopback, or link-local host. `allowed_identity_types` must include `kubernetes`.

```bash
aws dynamodb update-item \
  --table-name assumebound-tenants \
  --key '{"tenant_id": {"S": "customer-name"}}' \
  --update-expression "SET oidc_issuers = :issuers" \
  --expression-attribute-values '{
    ":issuers": {"L": [{"S": "https://kubernetes.example.com"}]}
  }'
```

### Switch to Credential Mint Mode

```bash
aws dynamodb update-item \
  --table-name assumebound-tenants \
  --key '{"tenant_id": {"S": "customer-name"}}' \
  --update-expression "SET credential_mode = :mode" \
  --expression-attribute-values '{
    ":mode": {"S": "mint_credentials"}
  }'
```

## Monitoring

### CloudWatch

This repository does not include a dashboard document. The API does not publish custom CloudWatch metrics. Useful platform metrics:
- Lambda invocation count and errors for the API function
- DynamoDB throttles
- The Function URL is not an API Gateway, so API Gateway 4xx/5xx metrics do not apply to this stack

### CloudWatch Alarms

```bash
# High error rate alarm
aws cloudwatch put-metric-alarm \
  --alarm-name assumebound-high-error-rate \
  --alarm-description "AssumeBound error rate > 5%" \
  --metric-name Errors \
  --namespace AWS/Lambda \
  --statistic Average \
  --period 300 \
  --evaluation-periods 2 \
  --threshold 0.05 \
  --comparison-operator GreaterThanThreshold \
  --dimensions Name=FunctionName,Value=assumebound-ApiHandler-XXX
```

## Backup and Recovery

### DynamoDB Backups

Point-in-time recovery is enabled on `assumebound-tenants` in the template. The other tables do not set it. To turn it on for that table again:

```bash
aws dynamodb update-continuous-backups \
  --table-name assumebound-tenants \
  --point-in-time-recovery-specification PointInTimeRecoveryEnabled=true
```

### S3 Versioning

Already enabled for audit bucket in template.

### Manual Backup

```bash
# Export tenants table
aws dynamodb scan \
  --table-name assumebound-tenants \
  --output json > tenants-backup-$(date +%Y%m%d).json

# Backup to S3
aws s3 cp tenants-backup-$(date +%Y%m%d).json \
  s3://your-backup-bucket/assumebound/
```

## Updates and Maintenance

### Update Application Code

```bash
# 1. Make changes to src/
# 2. Run tests
pytest tests/ -v

# 3. Build and deploy
sam build
sam deploy
```

### Rotate External IDs

Every 90 days:

```bash
# 1. Generate new external ID
NEW_EXTERNAL_ID=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")

# 2. Update customer's IAM role trust policy
# 3. Update tenant in DynamoDB

aws dynamodb update-item \
  --table-name assumebound-tenants \
  --key '{"tenant_id": {"S": "customer-name"}}' \
  --update-expression "SET external_id = :eid" \
  --expression-attribute-values '{
    ":eid": {"S": "'$NEW_EXTERNAL_ID'"}
  }'
```

## Troubleshooting

### Deployment Fails

**Issue**: Stack creation fails with IAM permissions error

**Solution**:
```bash
# Ensure your AWS credentials have CloudFormation, Lambda, IAM permissions
aws sts get-caller-identity

# Check IAM permissions
aws iam get-user
```

**Issue**: Circular dependency error

**Solution**: Ensure KMS key policy doesn't directly reference IAM role ARN. Use root account principal instead.

### Runtime Errors

**Issue**: AssumeRole fails with "Access Denied"

**Check**:
1. External ID matches between tenant config and customer role
2. Customer role trust policy includes AssumeBound account
3. Customer role exists and ARN is correct

```bash
# Test manually
aws sts assume-role \
  --role-arn <CUSTOMER_ROLE_ARN> \
  --role-session-name test \
  --external-id <EXTERNAL_ID>
```

**Issue**: OIDC verification fails

**Check**:
1. GitHub token not expired
2. Issuer URL is correct
3. JWKS is reachable

```bash
# Test OIDC endpoint
curl https://token.actions.githubusercontent.com/.well-known/openid-configuration
```

## Security Hardening

### Production Checklist

- [ ] Enable CloudTrail in both AssumeBound and customer accounts
- [ ] Enable VPC Flow Logs if Lambda is in VPC
- [ ] Set up AWS Config rules for compliance
- [ ] Enable GuardDuty
- [ ] Turn on automatic rotation for the symmetric audit encryption key. The RSA signing key does not support automatic rotation; keep its public key to verify older checkpoints if you replace it
- [ ] Review IAM policies quarterly
- [ ] Enable MFA for all admin access
- [ ] Set up AWS Backup for DynamoDB
- [ ] Configure S3 bucket policies with least privilege
- [ ] Enable S3 Object Lock for audit bucket
- [ ] Set up log aggregation (CloudWatch Logs Insights)
- [ ] Configure WAF rules if using API Gateway
- [ ] Enable DDoS protection with Shield Standard

## Cost Optimization

### Estimated Monthly Costs

For 1000 requests/month:
- Lambda: $0.00
- DynamoDB: ~$1.25 (on-demand)
- S3: ~$0.50
- KMS: ~$2.00 for the RSA signing key and the symmetric encryption key
- **Total: ~$3.75/month**

For 100,000 requests/month:
- Lambda: ~$2.00
- DynamoDB: ~$25.00
- S3: ~$5.00
- KMS: ~$2.00 for the two customer managed keys
- **Total: ~$34/month**

### Optimization Tips

1. **Use DynamoDB reserved capacity** for predictable workloads
2. **Enable S3 Intelligent-Tiering** for audit exports
3. **Set S3 lifecycle policies** to archive old audits to Glacier
4. **Use Lambda ARM architecture** (already configured)
5. **Monitor and optimize Lambda memory** allocation

## Next Steps

After deployment:

1. Set up monitoring dashboards
2. Configure CloudWatch alarms
3. Onboard first customer
4. Test full workflow end-to-end
5. Set up automated backups
6. Document runbooks for incidents
7. Schedule regular security reviews
8. Plan external ID rotation schedule
