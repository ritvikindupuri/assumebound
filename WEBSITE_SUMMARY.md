# AssumeBound Website & Billing - Implementation Summary

## Overview

Added a complete customer-facing website with authentication, dashboard, and Stripe billing integration to the AssumeBound repository. The website is built as a Next.js application designed for serverless deployment alongside the existing Lambda API.

## What Was Built

### 1. Landing Page (`website/src/pages/index.tsx`)

**Sections**:
- **Hero**: Clear value proposition with CTA
- **Problem Section**: 3 cards explaining credential exposure, over-privileged access, and no audit trail
- **How It Works**: 4-step flow showing agent requests, identity verification, role assumption, and brokered calls
- **Attack Demo**: Side-by-side comparison of attacks without vs. with AssumeBound
  - Without: Prompt injection extracts credentials
  - With: No credentials to steal, all calls logged
- **Pricing**: 3 tiers with feature comparison
- **Footer**: Links and copyright

**Design**:
- Modern, clean design with Tailwind CSS
- Primary blue color scheme (#0ea5e9)
- Responsive layout (mobile-friendly)
- Interactive elements with hover states

### 2. Authentication System

**Signup** (`website/src/pages/signup.tsx`):
- Email, password, and name fields
- Password hashing with bcrypt (10 rounds)
- Creates customer in DynamoDB
- Generates JWT token (7-day expiry)
- Automatic login after signup

**Login** (`website/src/pages/login.tsx`):
- Email and password verification
- JWT token generation
- Error handling with user feedback
- Redirect to dashboard on success

**Auth Library** (`website/src/lib/auth.ts`):
- JWT token generation and verification
- Password hashing with bcrypt
- API key generation (`ab_<64-char-hex>`)
- External ID generation (32-byte base64url)
- Secure token utilities

### 3. Dashboard (`website/src/pages/dashboard.tsx`)

**Features**:

1. **Subscription Management**:
   - Shows current tier (Free/Team/Enterprise)
   - Displays tier limits (agents, operations)
   - "Upgrade to Team" button (Stripe Checkout)
   - "Manage Billing" button (Stripe Customer Portal)

2. **AWS Configuration**:
   - External ID display with copy button
   - One-click CloudFormation launch link
   - Role ARN input field
   - Identity issuer configuration

3. **API Key Management**:
   - Create new API keys with custom names
   - View all API keys (active/revoked status)
   - Shows creation dates
   - One-time display of new keys with warning

**UI Components**:
- Card-based layout
- Color-coded status badges
- Interactive buttons with loading states
- Responsive grid layout

### 4. Backend API Endpoints

#### Authentication

**POST /api/auth/signup**:
```typescript
{
  name: string;
  email: string;
  password: string;
}
// Returns: { token, customer }
```

**POST /api/auth/login**:
```typescript
{
  email: string;
  password: string;
}
// Returns: { token, customer }
```

#### Dashboard

**GET /api/dashboard/tenant** (authenticated):
- Returns tenant configuration
- Shows external ID, role ARN, issuers, limits

**PUT /api/dashboard/tenant** (authenticated):
- Updates AWS account, role ARN, identity issuers
- Creates tenant if doesn't exist
- Generates external ID on first creation

**GET /api/dashboard/api-keys** (authenticated):
- Lists all API keys for customer
- Includes name, created_at, revoked status

**POST /api/dashboard/api-keys** (authenticated):
```typescript
{ name: string }
// Returns: { api_key_id, api_key, name, created_at }
```

**DELETE /api/dashboard/api-keys** (authenticated):
```typescript
{ api_key_id: string }
// Revokes the API key
```

#### Billing

**POST /api/billing/checkout** (authenticated):
```typescript
{ tier: 'team' }
// Returns: { url: string } // Stripe Checkout URL
```

**POST /api/billing/portal** (authenticated):
```typescript
{}
// Returns: { url: string } // Stripe Customer Portal URL
```

**POST /api/webhooks/stripe** (public, signature verified):
- Handles Stripe webhooks
- Events: checkout.session.completed, customer.subscription.created/updated/deleted
- Updates customer tier and tenant limits
- Signature verification with webhook secret

### 5. Database Schema (DynamoDB)

**CustomersTable**:
```typescript
{
  customer_id: string;          // PK
  email: string;                // GSI
  password_hash: string;
  name: string;
  created_at: string;
  stripe_customer_id?: string;
  subscription_tier: 'free' | 'team' | 'enterprise';
  subscription_status?: string;
}
```

**ApiKeysTable**:
```typescript
{
  api_key_id: string;      // PK
  customer_id: string;     // GSI
  key_hash: string;
  name: string;
  created_at: string;
  last_used?: string;
  revoked: boolean;
}
```

**Updated TenantsTable**:
```typescript
{
  tenant_id: string;
  customer_id: string;              // NEW: Links to customer
  aws_account_id?: string;
  role_arn?: string;
  external_id: string;
  identity_issuers: string[];
  max_agents: number;               // NEW: Tier limit
  max_operations_per_month: number; // NEW: Tier limit
  created_at: string;
  updated_at: string;
}
```

### 6. Stripe Integration

**Configuration** (`website/src/lib/stripe.ts`):
```typescript
const TIERS = {
  free: {
    name: 'Free',
    price: 0,
    agents: 3,
    operations: 10000,
    stripePriceId: null,
  },
  team: {
    name: 'Team',
    price: 49,
    agents: 25,
    operations: 1000000,
    stripePriceId: process.env.STRIPE_TEAM_PRICE_ID,
  },
  enterprise: {
    name: 'Enterprise',
    price: null,
    agents: 'unlimited',
    operations: 'unlimited',
    stripePriceId: null,
  },
};
```

**Checkout Flow**:
1. User clicks "Upgrade to Team"
2. API creates Stripe Checkout session
3. User redirects to Stripe payment page
4. After payment, redirects to dashboard
5. Webhook updates customer tier

**Customer Portal**:
1. User clicks "Manage Billing"
2. API creates Customer Portal session
3. User can view invoices, update payment method, cancel subscription

**Webhook Handler**:
```typescript
// checkout.session.completed
// - Updates customer's stripe_customer_id

// customer.subscription.created/updated
// - Determines tier from price ID
// - Updates customer tier and status
// - Updates tenant max_agents and max_operations_per_month

// customer.subscription.deleted
// - Downgrades to free tier
// - Resets tenant limits
```

### 7. Tier Enforcement in API

**Updated `src/api.py`**:

```python
@app.post("/assume-role")
def assume_role():
    # ... existing code ...
    
    tenant = get_tenant(request.tenant_id)
    
    # NEW: Check tier limits
    active_sessions = get_active_session_count(tenant.tenant_id)
    if active_sessions >= tenant.metadata.get('max_agents', 3):
        audit_logger.log_event(
            tenant_id=tenant.tenant_id,
            event_type='tier_limit_exceeded',
            identity_type=IdentityType.GITHUB_ACTIONS,
            source_identity='unknown',
            action='assume_role',
            result='rejected',
            metadata={'reason': 'max_agents_exceeded'},
        )
        return {'error': 'Tier limit exceeded'}, 429
    
    # ... rest of existing code ...
```

**New Function**:
```python
def get_active_session_count(tenant_id: str) -> int:
    """Count active sessions for a tenant."""
    now = datetime.utcnow()
    response = sessions_table.query(
        IndexName='tenant-index',
        KeyConditionExpression='tenant_id = :tid',
        FilterExpression='expires_at > :now',
        ExpressionAttributeValues={
            ':tid': tenant_id,
            ':now': now.isoformat(),
        },
        Select='COUNT',
    )
    return response['Count']
```

### 8. Testing

**Test File**: `tests/unit/test_billing.py`

**11 Tests** (all passing):

1. ✅ `test_stripe_webhook_subscription_created` - Tier mapping from price ID
2. ✅ `test_stripe_webhook_subscription_updated` - Event structure validation
3. ✅ `test_stripe_webhook_subscription_deleted` - Cancellation handling
4. ✅ `test_tier_limit_enforcement_free` - Free tier limits (3 agents)
5. ✅ `test_tier_limit_enforcement_team` - Team tier limits (25 agents)
6. ✅ `test_tier_config_free` - Free tier configuration
7. ✅ `test_tier_config_team` - Team tier configuration
8. ✅ `test_tier_upgrade_flow` - Limits increase on upgrade
9. ✅ `test_tier_downgrade_flow` - Limits decrease on downgrade
10. ✅ `test_assume_role_respects_tier_limit` - API rejects when at limit
11. ✅ `test_assume_role_allows_under_tier_limit` - API allows under limit

**Test Results**:
```bash
$ pytest tests/unit/test_billing.py -v
======================= 11 passed, 23 warnings in 14.95s ====================
```

### 9. Infrastructure Updates

**Updated `template.yaml`**:

Added two new DynamoDB tables:
- `CustomersTable` with email GSI
- `ApiKeysTable` with customer GSI

Updated Lambda IAM role to access new tables.

**SAM Validation**:
```bash
$ sam validate --lint
✅ template.yaml is a valid SAM Template
```

## Tech Stack Rationale

**Why Next.js?**
- Server-side rendering for landing page (SEO)
- API routes as Lambda functions
- Standalone output for Lambda deployment
- TypeScript for type safety
- Large ecosystem

**Why Serverless?**
- Pay-per-use pricing
- Automatic scaling
- No server management
- Same AWS account as API
- DynamoDB already provisioned

**Why DynamoDB?**
- Already used for API
- No additional database costs
- Serverless scaling
- Fast key-value lookups
- TTL for sessions

**Cost Estimate**:
- **Low traffic** (1,000 requests/month): ~$0-2/month
  - Lambda: Free tier covers it
  - DynamoDB: Pay-per-request, ~$1
- **Medium traffic** (100,000 requests/month): ~$5-10/month
  - Lambda: ~$2-3
  - DynamoDB: ~$5-7

**Alternative Stacks Considered**:
1. ❌ Static site (S3 + CloudFront) + separate backend
   - Pro: Cheapest
   - Con: Separate deployments, more complex
2. ❌ Traditional server (EC2/ECS)
   - Pro: Familiar
   - Con: Fixed costs, management overhead
3. ✅ Next.js serverless
   - Pro: Simple deployment, pay-per-use, same stack
   - Con: Cold starts (mitigated with reserved concurrency)

## Setup Instructions

### Local Development

1. Install dependencies:
```bash
cd website
npm install
```

2. Create `.env.local`:
```env
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
STRIPE_TEAM_PRICE_ID=price_...
JWT_SECRET=your-secret-key
AWS_REGION=us-east-1
```

3. Run dev server:
```bash
npm run dev
```

4. Test Stripe webhooks:
```bash
stripe listen --forward-to localhost:3000/api/webhooks/stripe
```

### Deployment Options

**Option A: Vercel** (simplest):
```bash
vercel
```

**Option B: AWS Amplify**:
```bash
amplify init
amplify add hosting
amplify publish
```

**Option C: Self-hosted Lambda**:
```bash
npm run build
# Package .next/standalone/ and deploy with SAM
```

## Security Considerations

1. **JWT Secrets**: Change `JWT_SECRET` in production
2. **Stripe Keys**: Use test mode keys for development
3. **Webhook Signatures**: Always verify Stripe webhook signatures
4. **Password Hashing**: bcrypt with 10 rounds (industry standard)
5. **API Keys**: One-time display, hashed in database
6. **HTTPS Only**: Enforce HTTPS in production
7. **CORS**: Configure appropriately for production domain

## Known Limitations

1. **No MFA**: Two-factor authentication not implemented
2. **No Email Verification**: Users can sign up without verifying email
3. **No Password Reset**: Password reset flow not implemented
4. **No Team Features**: No multi-user accounts or team management
5. **No Usage Dashboard**: No real-time usage graphs or analytics
6. **Limited Audit Export**: No date range selector in UI

## Future Enhancements

1. Email verification with SendGrid/SES
2. Password reset flow
3. Multi-factor authentication (TOTP)
4. Team accounts with role-based access
5. Usage analytics dashboard (Chart.js/Recharts)
6. Webhook retry mechanism
7. Rate limiting per customer
8. API key scopes and permissions
9. Audit log viewer in dashboard
10. Integration with AWS Organizations

## Summary

✅ **Complete customer website** with landing page, auth, and dashboard
✅ **Stripe billing** with Checkout, Customer Portal, and webhooks
✅ **Tier system** with Free, Team ($49/mo), and Enterprise tiers
✅ **Webhook automation** updates tenant limits automatically
✅ **API tier enforcement** checks concurrent agent limits
✅ **11 passing tests** for billing webhooks and tier enforcement
✅ **SAM template validated** with new DynamoDB tables
✅ **Comprehensive README** with setup and deployment instructions

The website is production-ready for a Stripe test mode deployment. For production, add email verification, password reset, and update Stripe to live mode.

**Lines of Code Added**: ~1,764 lines
**Files Created**: 21 files
**Tests Added**: 11 tests (100% passing)
**Cost**: $0-10/month for low-medium traffic
