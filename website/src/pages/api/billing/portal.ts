import type { NextApiResponse } from 'next';
import { withAuth, AuthenticatedRequest } from '../../../lib/middleware';
import { createCustomerPortalSession } from '../../../lib/stripe';
import { getCustomer } from '../../../lib/db';

async function handler(req: AuthenticatedRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const customer_id = req.user!.customer_id;
    const customer = await getCustomer(customer_id);
    
    if (!customer || !customer.stripe_customer_id) {
      return res.status(400).json({ error: 'No active subscription' });
    }
    
    const baseUrl = process.env.NEXT_PUBLIC_BASE_URL || 'http://localhost:3000';
    const session = await createCustomerPortalSession(
      customer.stripe_customer_id,
      `${baseUrl}/dashboard`
    );
    
    return res.status(200).json({ url: session.url });
  } catch (error: any) {
    console.error('Portal error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}

export default withAuth(handler);
