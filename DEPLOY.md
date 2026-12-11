# Deployment Guide

AssumeBound consists of two components:
1. **API**: AWS Lambda + DynamoDB (deployed via SAM)
2. **Website**: Next.js frontend (deployed on Vercel)

## Prerequisites

- AWS CLI configured with appropriate credentials
- AWS SAM CLI installed
- Node.js 18+ and npm
- Vercel CLI (optional, for CLI deployment)

---

## 1. Deploy the API (AWS)

### Step 1: Set Environment Variables

Create a `.env` file in the project root (do NOT commit this):

```bash
# AWS Configuration
AWS_REGION=us-east-1
AWS_ACCOUNT_ID=123456789012

# KMS & Audit
AUDIT_BUCKET=assumebound-audit-${AWS_ACCOUNT_ID}
KMS_KEY_ID=<will-be-generated-by-sam>

# Tables (auto-created by SAM)
TENANTS_TABLE=assumebound-tenants
SESSIONS_TABLE=assumebound-sessions
AUDIT_LOG_TABLE=assumebound-audit-log
APPROVALS_TABLE=assumebound-approvals
API_KEYS_TABLE=assumebound-api-keys
CUSTOMERS_TABLE=assumebound-customers

# Slack (for approvals)
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/YOUR/WEBHOOK/URL
```

### Step 2: Build and Deploy

```bash
# Validate SAM template
sam validate --lint

# Build
sam build

# Deploy (first time - creates resources)
sam deploy --guided

# Subsequent deploys
sam deploy
```

### Step 3: Note the Function URL

After deployment, SAM will output the Function URL. Save this as `API_URL` for the website.

```
Outputs:
  ApiFunctionUrl: https://abc123.lambda-url.us-east-1.on.aws/
```

---

## 2. Deploy the Website (Vercel)

### Environment Variables (Vercel Dashboard or CLI)

Required for production:

```bash
# App Configuration
NODE_ENV=production
NEXT_PUBLIC_APP_URL=https://your-domain.vercel.app
NEXT_PUBLIC_API_URL=https://abc123.lambda-url.us-east-1.on.aws

# Secrets (REQUIRED - must be strong random values)
JWT_SECRET=<generate-strong-random-string-32chars>
API_KEY_SECRET=<generate-strong-random-string-32chars>
CSRF_SECRET=<generate-strong-random-string-32chars>

# AWS DynamoDB (same as API)
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=<vercel-service-account-key>
AWS_SECRET_ACCESS_KEY=<vercel-service-account-secret>
CUSTOMERS_TABLE=assumebound-customers
API_KEYS_TABLE=assumebound-api-keys
TENANTS_TABLE=assumebound-tenants
RATE_LIMIT_TABLE=assumebound-rate-limits
VERIFICATION_TOKENS_TABLE=assumebound-verification-tokens
SESSIONS_TABLE=assumebound-sessions

# Email (for verification and password reset)
EMAIL_PROVIDER=console  # or 'ses' for production
FROM_EMAIL=noreply@assumebound.com  # if using SES
```

### Generate Strong Secrets

```bash
# Generate secure random secrets
node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"
```

### Deploy to Vercel

#### Option A: Vercel Dashboard (Recommended)

1. Import your Git repository to Vercel
2. Set the root directory to `website/`
3. Add all environment variables in Settings → Environment Variables
4. Deploy

#### Option B: Vercel CLI

```bash
cd website

# Login to Vercel
vercel login

# Deploy
vercel --prod

# Set environment variables
vercel env add JWT_SECRET
vercel env add API_KEY_SECRET
# ... (repeat for all required vars)
```

---

## 3. Test the Deployment

### API Health Check

```bash
curl https://abc123.lambda-url.us-east-1.on.aws/v1/health
```

Should return: `{"status": "healthy"}`

### Website Health Check

```bash
curl https://your-domain.vercel.app/api/auth/me
```

Should return 401 (not authenticated) - this confirms the API is running.

### Full Test

1. Visit `https://your-domain.vercel.app`
2. Sign up for an account
3. Check console logs for verification email (if using console provider)
4. Try the demo at `/demo`

---

## 4. Post-Deployment

### Set Up Monitoring

- **API**: CloudWatch Logs for Lambda
- **Website**: Vercel Analytics + Logs
- **Errors**: Configure error tracking (Sentry, etc.)

### Enable AWS SES (for production emails)

1. Verify domain in AWS SES
2. Request production access (move out of sandbox)
3. Set `EMAIL_PROVIDER=ses` in Vercel environment
4. Redeploy website

### Create First Customer

```bash
# Option 1: Use the website signup
# Option 2: Use the CLI
cd cli
./assumebound --api-url https://abc123.lambda-url.us-east-1.on.aws signup
```

---

## Troubleshooting

### API Deployment Fails

- Check AWS credentials: `aws sts get-caller-identity`
- Verify SAM template: `sam validate --lint`
- Check CloudFormation stack events in AWS Console

### Website Fails to Start

- Check all required environment variables are set
- In production, ensure NO default secret values remain
- Check Vercel deployment logs

---

## Security Checklist

Before going live:

- [ ] All secrets use strong random values (not defaults)
- [ ] HTTPS enabled on website (Vercel handles this)
- [ ] AWS credentials follow least privilege
- [ ] KMS key policies restrict access
- [ ] DynamoDB tables have encryption enabled
- [ ] Rate limiting configured
- [ ] Session cookies use Secure + SameSite=Strict
- [ ] Email verification enabled
- [ ] Audit logs monitored

---

## Cost Estimates

### AWS (API)

- Lambda: ~$0.20/1M requests (AWS includes 1M requests/month)
- DynamoDB: ~$1.25/month (AWS includes 25GB storage and 25 WCU/RCU)
- S3: ~$0.023/GB (AWS includes 5GB)
- KMS: $1/month per key
- Data transfer: ~$0.09/GB

**Estimated**: $5-20/month for small-medium usage

---

## Scaling

### Horizontal Scaling

- **Lambda**: Auto-scales to handle load
- **DynamoDB**: On-demand capacity scales automatically
- **Vercel**: Auto-scales with traffic

### Performance Optimization

- Use DynamoDB DAX for caching hot data
- Enable CloudFront in front of Lambda Function URL
- Use Vercel Edge Functions for geo-routing
- Add read replicas for high-traffic regions

---

## Backup & Disaster Recovery

### DynamoDB

Enable point-in-time recovery:

```bash
aws dynamodb update-continuous-backups \
  --table-name assumebound-tenants \
  --point-in-time-recovery-specification PointInTimeRecoveryEnabled=true
```

### S3 Audit Logs

Enable versioning and lifecycle policies:

```bash
aws s3api put-bucket-versioning \
  --bucket assumebound-audit-${AWS_ACCOUNT_ID} \
  --versioning-configuration Status=Enabled
```

---

## Support

For issues:
1. Check CloudWatch Logs (API) or Vercel Logs (Website)
2. Review GitHub issues
3. Contact support@assumebound.com
