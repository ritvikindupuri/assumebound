import type { NextApiRequest, NextApiResponse } from 'next';
import { getSession, parseSessionCookie } from '../../../lib/sessions';
import { getCustomer } from '../../../lib/db';

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'GET') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const sessionId = parseSessionCookie(req.headers.cookie);
    
    if (!sessionId) {
      return res.status(401).json({ error: 'Not authenticated' });
    }
    
    const session = await getSession(sessionId);
    
    if (!session) {
      return res.status(401).json({ error: 'Invalid or expired session' });
    }
    
    // Fetch full customer details
    const customer = await getCustomer(session.customer_id);
    
    if (!customer) {
      return res.status(404).json({ error: 'Customer not found' });
    }
    
    return res.status(200).json({
      customer: {
        customer_id: customer.customer_id,
        email: customer.email,
        name: customer.name,
        subscription_tier: customer.subscription_tier,
      },
    });
  } catch (error: any) {
    console.error('Get current user error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}
