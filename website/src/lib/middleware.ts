import type { NextApiHandler, NextApiRequest, NextApiResponse } from 'next';
import { getSession, parseSessionCookie } from './sessions';

export interface AuthenticatedRequest extends NextApiRequest {
  user?: { customer_id: string; email: string };
  customer_id: string;
}

type AuthedHandler = (
  req: AuthenticatedRequest,
  res: NextApiResponse,
) => unknown | Promise<unknown>;

async function attachUser(req: AuthenticatedRequest, res: NextApiResponse): Promise<boolean> {
  const sessionId = parseSessionCookie(req.headers.cookie);
  if (!sessionId) {
    res.status(401).json({ error: 'Not authenticated' });
    return false;
  }
  const session = await getSession(sessionId);
  if (!session) {
    res.status(401).json({ error: 'Invalid or expired session' });
    return false;
  }
  req.user = { customer_id: session.customer_id, email: session.email };
  req.customer_id = session.customer_id;
  return true;
}

function csrfToken(req: NextApiRequest): string | undefined {
  const header = req.headers['x-csrf-token'];
  if (Array.isArray(header)) {
    return header[0];
  }
  return header;
}

export function withAuth(handler: AuthedHandler): NextApiHandler {
  return async (req, res) => {
    const authed = req as AuthenticatedRequest;
    if (!(await attachUser(authed, res))) {
      return;
    }
    return handler(authed, res);
  };
}

export function requireCsrf(handler: AuthedHandler): NextApiHandler {
  return async (req, res) => {
    const authed = req as AuthenticatedRequest;
    if (!(await attachUser(authed, res))) {
      return;
    }
    if (req.method !== 'GET' && req.method !== 'HEAD' && req.method !== 'OPTIONS') {
      const sessionId = parseSessionCookie(req.headers.cookie);
      const session = sessionId ? await getSession(sessionId) : null;
      const token = csrfToken(req);
      if (!session || !token || token !== session.csrf_token) {
        res.status(403).json({ error: 'Invalid CSRF token' });
        return;
      }
    }
    return handler(authed, res);
  };
}
