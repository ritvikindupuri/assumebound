import type { NextApiRequest, NextApiResponse } from 'next';
import { getCustomerByEmail } from '../../../lib/db';
import { createVerificationToken } from '../../../lib/tokens';
import { sendPasswordResetEmail } from '../../../lib/email';
import { checkRateLimit } from '../../../lib/rateLimit';

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const { email } = req.body;
    
    if (!email) {
      return res.status(400).json({ error: 'Email required' });
    }

    // Rate limiting
    const clientIp = (req.headers['x-forwarded-for'] as string)?.split(',')[0] || req.socket.remoteAddress || 'unknown';
    const rateLimitKey = `reset:${clientIp}`;
    const allowed = await checkRateLimit(rateLimitKey, 3, 15 * 60); // 3 per 15 min
    
    if (!allowed) {
      return res.status(429).json({ error: 'Too many reset requests' });
    }

    // Check if customer exists (don't reveal if they don't for security)
    const customer = await getCustomerByEmail(email);
    
    if (customer) {
      const token = await createVerificationToken(email, 'password_reset');
      await sendPasswordResetEmail(email, token);
    }
    
    // Always return success to prevent email enumeration
    return res.status(200).json({ success: true, message: 'If the email exists, a reset link has been sent' });
  } catch (error: any) {
    console.error('Request reset error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}
