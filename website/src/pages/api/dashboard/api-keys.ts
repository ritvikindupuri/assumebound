import type { NextApiResponse } from 'next';
import { requireCsrf, AuthenticatedRequest } from '../../../lib/middleware';
import { getApiKeys, createApiKey as dbCreateApiKey, revokeApiKey as dbRevokeApiKey } from '../../../lib/db';
import { generateApiKey } from '../../../lib/apiKeys';
import { randomBytes } from 'crypto';

async function handler(req: AuthenticatedRequest, res: NextApiResponse) {
  const customer_id = req.customer_id;
  
  if (req.method === 'GET') {
    try {
      const apiKeys = await getApiKeys(customer_id);
      return res.status(200).json({ api_keys: apiKeys });
    } catch (error: any) {
      console.error('Get API keys error:', error);
      return res.status(500).json({ error: 'Internal server error' });
    }
  }
  
  if (req.method === 'POST') {
    try {
      const { name } = req.body;
      
      if (!name) {
        return res.status(400).json({ error: 'Name is required' });
      }
      
      const [plaintextKey, hashedKey] = generateApiKey();
      const api_key_id = randomBytes(16).toString('hex');
      
      await dbCreateApiKey({
        api_key_id,
        customer_id,
        key_hash: hashedKey,
        name,
        created_at: new Date().toISOString(),
        revoked: false,
      });
      
      return res.status(201).json({
        api_key_id,
        api_key: plaintextKey, // Return plaintext only once
        name,
        created_at: new Date().toISOString(),
      });
    } catch (error: any) {
      console.error('Create API key error:', error);
      return res.status(500).json({ error: 'Internal server error' });
    }
  }
  
  if (req.method === 'DELETE') {
    try {
      const { api_key_id } = req.body;
      
      if (!api_key_id) {
        return res.status(400).json({ error: 'API key ID is required' });
      }
      
      await dbRevokeApiKey(api_key_id);
      
      return res.status(200).json({ success: true });
    } catch (error: any) {
      console.error('Revoke API key error:', error);
      return res.status(500).json({ error: 'Internal server error' });
    }
  }
  
  return res.status(405).json({ error: 'Method not allowed' });
}

export default requireCsrf(handler);
