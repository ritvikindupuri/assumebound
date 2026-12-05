import type { NextApiRequest, NextApiResponse } from 'next';
import { getCustomerByEmail, updateCustomer } from '../../../lib/db';
import { verifyToken, deleteToken } from '../../../lib/tokens';
import { hashPassword } from '../../../lib/auth';

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const { token, password } = req.body;
    
    if (!token || !password) {
      return res.status(400).json({ error: 'Token and password required' });
    }

    if (password.length < 8) {
      return res.status(400).json({ error: 'Password must be at least 8 characters' });
    }

    const email = await verifyToken(token, 'password_reset');
    
    if (!email) {
      return res.status(400).json({ error: 'Invalid or expired token' });
    }

    const customer = await getCustomerByEmail(email);
    
    if (!customer) {
      return res.status(404).json({ error: 'Customer not found' });
    }

    const password_hash = await hashPassword(password);
    await updateCustomer({ customer_id: customer.customer_id, password_hash });
    await deleteToken(token);
    
    return res.status(200).json({ success: true });
  } catch (error: any) {
    console.error('Reset password error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}
