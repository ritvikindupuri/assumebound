import type { NextApiRequest, NextApiResponse } from 'next';
import { getCustomerByEmail } from '../../../lib/db';
import { verifyPassword } from '../../../lib/auth';
import { createSession, getSessionCookieOptions, serializeSessionCookie } from '../../../lib/sessions';
import { checkRateLimit } from '../../../lib/rateLimit';

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const { email, password } = req.body;
    
    if (!email || !password) {
      return res.status(400).json({ error: 'Missing required fields' });
    }

    // Rate limiting: 5 attempts per IP per 15 minutes
    const clientIp = (req.headers['x-forwarded-for'] as string)?.split(',')[0] || req.socket.remoteAddress || 'unknown';
    const rateLimitKey = `login:${clientIp}`;
    const allowed = await checkRateLimit(rateLimitKey, 5, 15 * 60);
    
    if (!allowed) {
      return res.status(429).json({ error: 'Too many login attempts. Please try again later.' });
    }
    
    const customer = await getCustomerByEmail(email);
    if (!customer) {
      return res.status(401).json({ error: 'Invalid credentials' });
    }
    
    const isValid = await verifyPassword(password, customer.password_hash);
    if (!isValid) {
      return res.status(401).json({ error: 'Invalid credentials' });
    }
    
    // Create session with httpOnly cookie
    const session = await createSession(customer.customer_id, customer.email);
    const cookieOptions = getSessionCookieOptions();
    const cookie = serializeSessionCookie('session_id', session.session_id, cookieOptions);
    
    res.setHeader('Set-Cookie', cookie);
    
    return res.status(200).json({
      success: true,
      csrf_token: session.csrf_token,
      customer: {
        customer_id: customer.customer_id,
        email: customer.email,
        name: customer.name,
        subscription_tier: customer.subscription_tier,
      },
    });
  } catch (error: any) {
    console.error('Login error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}
