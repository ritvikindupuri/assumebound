import type { NextApiRequest, NextApiResponse } from 'next';
import { deleteSession, parseSessionCookie, getSessionCookieOptions, serializeSessionCookie } from '../../../lib/sessions';

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const sessionId = parseSessionCookie(req.headers.cookie);
    
    if (sessionId) {
      await deleteSession(sessionId);
    }
    
    // Clear the cookie
    const cookieOptions = {
      ...getSessionCookieOptions(),
      maxAge: 0, // Expire immediately
    };
    const cookie = serializeSessionCookie('session_id', '', cookieOptions);
    
    res.setHeader('Set-Cookie', cookie);
    
    return res.status(200).json({ success: true });
  } catch (error: any) {
    console.error('Logout error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}
