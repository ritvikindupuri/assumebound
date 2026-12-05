import type { NextApiRequest, NextApiResponse } from 'next';
import { createCustomer, getCustomerByEmail } from '../../../lib/db';
import { hashPassword } from '../../../lib/auth';
import { createSession, getSessionCookieOptions, serializeSessionCookie } from '../../../lib/sessions';
import { checkRateLimit } from '../../../lib/rateLimit';
import { randomBytes } from 'crypto';

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const { email, password, name } = req.body;
    
    if (!email || !password || !name) {
      return res.status(400).json({ error: 'Missing required fields' });
    }

    // Rate limiting: 5 attempts per IP per 15 minutes
    const clientIp = (req.headers['x-forwarded-for'] as string)?.split(',')[0] || req.socket.remoteAddress || 'unknown';
    const rateLimitKey = `signup:${clientIp}`;
    const allowed = await checkRateLimit(rateLimitKey, 5, 15 * 60);
    
    if (!allowed) {
      return res.status(429).json({ error: 'Too many signup attempts. Please try again later.' });
    }
    
    const existing = await getCustomerByEmail(email);
    if (existing) {
      return res.status(400).json({ error: 'Email already registered' });
    }
    
    const customer_id = randomBytes(16).toString('hex');
    const password_hash = await hashPassword(password);
    
    await createCustomer({
      customer_id,
      email,
      password_hash,
      name,
      created_at: new Date().toISOString(),
      subscription_tier: 'free',
    });
    
    // Create session with httpOnly cookie
    const session = await createSession(customer_id, email);
    const cookieOptions = getSessionCookieOptions();
    const cookie = serializeSessionCookie('session_id', session.session_id, cookieOptions);
    
    res.setHeader('Set-Cookie', cookie);
    
    return res.status(201).json({
      success: true,
      csrf_token: session.csrf_token,
      customer: {
        customer_id,
        email,
        name,
        subscription_tier: 'free',
      },
    });
  } catch (error: any) {
    console.error('Signup error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}
