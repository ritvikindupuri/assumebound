import type { NextApiRequest, NextApiResponse } from 'next';
import { buffer } from 'micro';
import { constructWebhookEvent, getTierFromPriceId, TIERS } from '../../../lib/stripe';
import { updateCustomerTier, updateCustomerStripeId, getCustomer, getCustomerTenant, updateTenantConfig } from '../../../lib/db';
import { isWebhookEventProcessed, markWebhookEventProcessed } from '../../../lib/webhookEvents';

export const config = {
  api: {
    bodyParser: false,
  },
};

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  
  try {
    const buf = await buffer(req);
    const signature = req.headers['stripe-signature'] as string;
    
    if (!signature) {
      return res.status(400).json({ error: 'Missing signature' });
    }
    
    const event = await constructWebhookEvent(buf, signature);
    
    // Idempotency check
    const alreadyProcessed = await isWebhookEventProcessed(event.id);
    if (alreadyProcessed) {
      console.log(`Webhook event ${event.id} already processed, skipping`);
      return res.status(200).json({ received: true, skipped: true });
    }
    
    console.log('Stripe webhook event:', event.type);
    
    switch (event.type) {
      case 'checkout.session.completed': {
        const session = event.data.object as any;
        const customer_id = session.metadata?.customer_id;
        const stripe_customer_id = session.customer;
        
        if (customer_id && stripe_customer_id) {
          await updateCustomerStripeId(customer_id, stripe_customer_id);
        }
        break;
      }
      
      case 'customer.subscription.created':
      case 'customer.subscription.updated': {
        const subscription = event.data.object as any;
        const stripe_customer_id = subscription.customer;
        const status = subscription.status;
        const priceId = subscription.items.data[0]?.price.id;
        
        if (!priceId) break;
        
        const tier = getTierFromPriceId(priceId);
        const tierConfig = TIERS[tier];
        
        const customer = await getCustomer(stripe_customer_id);
        if (!customer) {
          console.error('Customer not found for stripe customer:', stripe_customer_id);
          break;
        }
        
        await updateCustomerTier(customer.customer_id, tier, status);
        
        const tenant = await getCustomerTenant(customer.customer_id);
        if (tenant) {
          await updateTenantConfig({
            tenant_id: tenant.tenant_id,
            max_agents: typeof tierConfig.agents === 'number' ? tierConfig.agents : 999999,
            max_operations_per_month: typeof tierConfig.operations === 'number' ? tierConfig.operations : 999999999,
          });
        }
        
        console.log(`Updated customer ${customer.customer_id} to ${tier} tier`);
        break;
      }
      
      case 'customer.subscription.deleted': {
        const subscription = event.data.object as any;
        const stripe_customer_id = subscription.customer;
        
        const customer = await getCustomer(stripe_customer_id);
        if (!customer) break;
        
        await updateCustomerTier(customer.customer_id, 'free', 'canceled');
        
        const tenant = await getCustomerTenant(customer.customer_id);
        if (tenant) {
          await updateTenantConfig({
            tenant_id: tenant.tenant_id,
            max_agents: TIERS.free.agents,
            max_operations_per_month: TIERS.free.operations,
          });
        }
        
        console.log(`Downgraded customer ${customer.customer_id} to free tier`);
        break;
      }
    }
    
    // Mark event as processed
    await markWebhookEventProcessed(event.id, event.type);
    
    return res.status(200).json({ received: true });
  } catch (error: any) {
    console.error('Webhook error:', error);
    return res.status(400).json({ error: error.message });
  }
}
