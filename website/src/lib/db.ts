import { dynamodb, table } from './dynamo';

export type Customer = {
  customer_id: string;
  email: string;
  password_hash: string;
  name: string;
  created_at: string;
  subscription_tier?: string;
  subscription_status?: string;
  stripe_customer_id?: string;
  tenant_id?: string;
};

export type TenantConfig = {
  tenant_id: string;
  customer_id?: string;
  name?: string;
  aws_account_id?: string;
  role_arn?: string;
  external_id?: string;
  identity_issuers?: string[];
  max_agents?: number;
  max_operations_per_month?: number;
  [key: string]: unknown;
};

function customersTable(): string {
  return table('CUSTOMERS_TABLE', 'assumebound-customers');
}

function apiKeysTable(): string {
  return table('API_KEYS_TABLE', 'assumebound-api-keys');
}

function tenantsTable(): string {
  return table('TENANTS_TABLE', 'assumebound-tenants');
}

function readMetadata(item: Record<string, unknown> | undefined): Record<string, unknown> {
  if (!item || item.metadata == null) {
    return {};
  }
  if (typeof item.metadata === 'string') {
    try {
      return JSON.parse(item.metadata);
    } catch {
      return {};
    }
  }
  if (typeof item.metadata === 'object') {
    return { ...(item.metadata as Record<string, unknown>) };
  }
  return {};
}

function asStringList(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.map(String);
  }
  if (typeof value === 'string' && value) {
    try {
      const parsed = JSON.parse(value);
      return Array.isArray(parsed) ? parsed.map(String) : [];
    } catch {
      return [];
    }
  }
  return [];
}

export async function createCustomer(customer: Customer): Promise<void> {
  await dynamodb.put({
    TableName: customersTable(),
    Item: customer,
    ConditionExpression: 'attribute_not_exists(customer_id)',
  }).promise();
}

export async function getCustomerByEmail(email: string): Promise<Customer | null> {
  const result = await dynamodb.query({
    TableName: customersTable(),
    IndexName: 'email-index',
    KeyConditionExpression: 'email = :email',
    ExpressionAttributeValues: { ':email': email },
    Limit: 1,
  }).promise();
  return (result.Items?.[0] as Customer | undefined) || null;
}

export async function getCustomer(id: string): Promise<Customer | null> {
  const byId = await dynamodb.get({
    TableName: customersTable(),
    Key: { customer_id: id },
  }).promise();
  if (byId.Item) {
    return byId.Item as Customer;
  }
  const scanned = await dynamodb.scan({
    TableName: customersTable(),
    FilterExpression: 'stripe_customer_id = :sid',
    ExpressionAttributeValues: { ':sid': id },
  }).promise();
  return (scanned.Items?.[0] as Customer | undefined) || null;
}

export async function updateCustomer(updates: { customer_id: string } & Record<string, unknown>): Promise<void> {
  const { customer_id, ...fields } = updates;
  const names: Record<string, string> = {};
  const values: Record<string, unknown> = {};
  const sets: string[] = [];
  Object.entries(fields).forEach(([key, value], index) => {
    if (value === undefined) {
      return;
    }
    names[`#k${index}`] = key;
    values[`:v${index}`] = value;
    sets.push(`#k${index} = :v${index}`);
  });
  if (sets.length === 0) {
    return;
  }
  await dynamodb.update({
    TableName: customersTable(),
    Key: { customer_id },
    UpdateExpression: `SET ${sets.join(', ')}`,
    ExpressionAttributeNames: names,
    ExpressionAttributeValues: values,
  }).promise();
}

export async function updateCustomerTier(
  customerId: string,
  tier: string,
  status: string,
): Promise<void> {
  await updateCustomer({
    customer_id: customerId,
    subscription_tier: tier,
    subscription_status: status,
  });
}

export async function updateCustomerStripeId(customerId: string, stripeCustomerId: string): Promise<void> {
  await updateCustomer({
    customer_id: customerId,
    stripe_customer_id: stripeCustomerId,
  });
}

export async function getApiKeys(customerId: string): Promise<Record<string, unknown>[]> {
  const result = await dynamodb.query({
    TableName: apiKeysTable(),
    IndexName: 'customer-index',
    KeyConditionExpression: 'customer_id = :cid',
    ExpressionAttributeValues: { ':cid': customerId },
  }).promise();
  return (result.Items || []).map((item) => {
    const { key_hash: _keyHash, ...rest } = item;
    return rest;
  });
}

export async function createApiKey(item: Record<string, unknown>): Promise<void> {
  await dynamodb.put({
    TableName: apiKeysTable(),
    Item: item,
  }).promise();
}

export async function revokeApiKey(apiKeyId: string): Promise<void> {
  await dynamodb.update({
    TableName: apiKeysTable(),
    Key: { api_key_id: apiKeyId },
    UpdateExpression: 'SET revoked = :revoked',
    ExpressionAttributeValues: { ':revoked': true },
  }).promise();
}

export async function getTenantConfig(tenantId: string): Promise<TenantConfig | null> {
  const result = await dynamodb.get({
    TableName: tenantsTable(),
    Key: { tenant_id: tenantId },
  }).promise();
  if (!result.Item) {
    return null;
  }
  const item = result.Item;
  const metadata = readMetadata(item);
  const issuers = asStringList(item.identity_issuers || item.oidc_issuers || metadata.identity_issuers);
  return {
    ...item,
    tenant_id: tenantId,
    identity_issuers: issuers,
    oidc_issuers: asStringList(item.oidc_issuers || issuers),
    max_agents: Number(item.max_agents ?? metadata.max_agents ?? 3),
    max_operations_per_month: Number(item.max_operations_per_month ?? item.free_tier_limit ?? 10000),
    metadata,
  };
}

export async function getCustomerTenant(customerId: string): Promise<TenantConfig | null> {
  const customer = await getCustomer(customerId);
  if (!customer?.tenant_id) {
    return null;
  }
  return getTenantConfig(customer.tenant_id);
}

export async function updateTenantConfig(config: TenantConfig): Promise<void> {
  const existing = await getTenantConfig(config.tenant_id);
  const now = new Date().toISOString();
  const metadata = existing ? readMetadata(existing) : {};
  const issuers = config.identity_issuers !== undefined
    ? config.identity_issuers
    : asStringList(existing?.identity_issuers || metadata.identity_issuers);
  const maxAgents = Number(config.max_agents ?? existing?.max_agents ?? metadata.max_agents ?? 3);
  const maxOperations = Number(
    config.max_operations_per_month ?? existing?.max_operations_per_month ?? existing?.free_tier_limit ?? 10000,
  );
  const customerId = config.customer_id || (existing?.customer_id as string | undefined);
  const nextMetadata = {
    ...metadata,
    max_agents: maxAgents,
    identity_issuers: issuers,
    oidc_issuers: issuers,
    customer_id: customerId,
  };
  const item: Record<string, unknown> = {
    tenant_id: config.tenant_id,
    name: (existing?.name as string) || config.name || 'AssumeBound tenant',
    role_arn: config.role_arn !== undefined ? config.role_arn : (existing?.role_arn || ''),
    external_id: config.external_id || existing?.external_id,
    credential_mode: existing?.credential_mode || 'brokered_call',
    allowed_identity_types: existing?.allowed_identity_types || [
      'github_actions',
      'kubernetes',
      'sandbox_jwt',
      'laptop_agent',
    ],
    max_session_duration: existing?.max_session_duration || 3600,
    require_approval: existing?.require_approval ?? false,
    free_tier_limit: maxOperations,
    created_at: existing?.created_at || now,
    updated_at: now,
    metadata: JSON.stringify(nextMetadata),
    identity_issuers: issuers,
    oidc_issuers: issuers,
    approvers: existing?.approvers || [],
    customer_id: customerId,
    aws_account_id: config.aws_account_id !== undefined
      ? config.aws_account_id
      : (existing?.aws_account_id || ''),
    max_agents: maxAgents,
    max_operations_per_month: maxOperations,
  };
  await dynamodb.put({
    TableName: tenantsTable(),
    Item: item,
  }).promise();
  if (customerId) {
    await updateCustomer({ customer_id: customerId, tenant_id: config.tenant_id });
  }
}
