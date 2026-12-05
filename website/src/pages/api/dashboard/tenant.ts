import type { NextApiResponse } from 'next';
import { withAuth, AuthenticatedRequest } from '../../../lib/middleware';
import { getCustomerTenant, updateTenantConfig, getTenantConfig } from '../../../lib/db';
import { generateExternalId } from '../../../lib/auth';
import { randomBytes } from 'crypto';

async function handler(req: AuthenticatedRequest, res: NextApiResponse) {
  const customer_id = req.user!.customer_id;
  
  if (req.method === 'GET') {
    try {
      const tenant = await getCustomerTenant(customer_id);
      return res.status(200).json({ tenant });
    } catch (error: any) {
      console.error('Get tenant error:', error);
      return res.status(500).json({ error: 'Internal server error' });
    }
  }
  
  if (req.method === 'PUT') {
    try {
      const { aws_account_id, role_arn, identity_issuers } = req.body;
      
      let tenant = await getCustomerTenant(customer_id);
      
      if (!tenant) {
        const tenant_id = randomBytes(16).toString('hex');
        const external_id = generateExternalId();
        
        await updateTenantConfig({
          tenant_id,
          customer_id,
          external_id,
          aws_account_id: aws_account_id || '',
          role_arn: role_arn || '',
          identity_issuers: identity_issuers || [],
          max_agents: 3,
          max_operations_per_month: 10000,
        });
        
        tenant = await getTenantConfig(tenant_id);
      } else {
        await updateTenantConfig({
          tenant_id: tenant.tenant_id,
          aws_account_id,
          role_arn,
          identity_issuers,
        });
        
        tenant = await getTenantConfig(tenant.tenant_id);
      }
      
      return res.status(200).json({ tenant });
    } catch (error: any) {
      console.error('Update tenant error:', error);
      return res.status(500).json({ error: 'Internal server error' });
    }
  }
  
  return res.status(405).json({ error: 'Method not allowed' });
}

export default withAuth(handler);
