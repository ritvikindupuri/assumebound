import type { NextApiResponse } from 'next';
import { withAuth, AuthenticatedRequest } from '../../../lib/middleware';
import { createCheckoutSession, TIERS } from '../../../lib/stripe';

async function handler(req: AuthenticatedRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const { tier } = req.body;
    const customer_id = req.user!.customer_id;
    const email = req.user!.email;
    
    if (tier !== 'team') {
      return res.status(400).json({ error: 'Invalid tier' });
    }
    
    const priceId = TIERS.team.stripePriceId;
    if (!priceId) {
      return res.status(500).json({ error: 'Price ID not configured' });
    }
    
    const baseUrl = process.env.NEXT_PUBLIC_BASE_URL || 'http://localhost:3000';
    const session = await createCheckoutSession(
      customer_id,
      email,
      priceId,
      `${baseUrl}/dashboard?checkout=success`,
      `${baseUrl}/dashboard?checkout=canceled`
    );
    
    return res.status(200).json({ url: session.url });
  } catch (error: any) {
    console.error('Checkout error:', error);
    return res.status(500).json({ error: 'Internal server error' });
  }
}

export default withAuth(handler);
