import { useState, useEffect } from 'react';
import { useRouter } from 'next/router';
import Head from 'next/head';
import { useAuth, authenticatedFetch } from '../lib/useAuth';

export default function Dashboard() {
  const router = useRouter();
  const { customer, loading: authLoading, logout } = useAuth();
  const [tenant, setTenant] = useState<any>(null);
  const [apiKeys, setApiKeys] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [newKeyName, setNewKeyName] = useState('');
  const [newApiKey, setNewApiKey] = useState('');

  useEffect(() => {
    if (!authLoading && customer) {
      fetchData();
    }
  }, [authLoading, customer]);

  const fetchData = async () => {
    try {
      const [tenantRes, keysRes] = await Promise.all([
        authenticatedFetch('/api/dashboard/tenant'),
        authenticatedFetch('/api/dashboard/api-keys'),
      ]);
      
      if (tenantRes.ok) setTenant((await tenantRes.json()).tenant);
      if (keysRes.ok) setApiKeys((await keysRes.json()).api_keys);
    } finally {
      setLoading(false);
    }
  };

  const createApiKey = async () => {
    const res = await authenticatedFetch('/api/dashboard/api-keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: newKeyName }),
    });
    
    if (res.ok) {
      const data = await res.json();
      setNewApiKey(data.api_key);
      setNewKeyName('');
      fetchData();
    }
  };

  const cfnLaunchUrl = tenant ? 
    `https://console.aws.amazon.com/cloudformation/home#/stacks/create/review?templateURL=https://assumebound-templates.s3.amazonaws.com/customer-onboarding.yaml&param_ExternalId=${tenant.external_id}` 
    : '';

  const handleUpgrade = async () => {
    const token = localStorage.getItem('token');
    const res = await fetch('/api/billing/checkout', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ tier: 'team' }),
    });
    
    if (res.ok) {
      const data = await res.json();
      window.location.href = data.url;
    }
  };

  const handleManageBilling = async () => {
    const token = localStorage.getItem('token');
    const res = await fetch('/api/billing/portal', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    });
    
    if (res.ok) {
      const data = await res.json();
      window.location.href = data.url;
    }
  };

  if (loading) {
    return <div className="min-h-screen flex items-center justify-center">Loading...</div>;
  }

  return (
    <>
      <Head>
        <title>Dashboard - AssumeBound</title>
      </Head>
      <div className="min-h-screen bg-gray-50">
        <nav className="bg-white border-b border-gray-200">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4">
            <div className="flex justify-between items-center">
              <h1 className="text-2xl font-bold text-primary-600">AssumeBound Dashboard</h1>
              <div className="flex items-center gap-4">
                <span className="text-sm text-gray-600">{customer?.email}</span>
                <span className="px-3 py-1 bg-primary-100 text-primary-800 rounded-full text-sm font-semibold">
                  {customer?.subscription_tier || 'free'}
                </span>
                <button onClick={logout} className="text-sm text-gray-600 hover:text-gray-900">
                  Logout
                </button>
              </div>
            </div>
          </div>
        </nav>

        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
          {/* Billing */}
          <div className="card">
            <h2 className="text-xl font-bold mb-4">Subscription</h2>
            <div className="flex items-center justify-between">
              <div>
                <p className="text-gray-600">Current Plan: <span className="font-semibold capitalize">{customer?.subscription_tier || 'free'}</span></p>
                {tenant && (
                  <p className="text-sm text-gray-500 mt-1">
                    {tenant.max_agents} agents • {tenant.max_operations_per_month.toLocaleString()} ops/month
                  </p>
                )}
              </div>
              <div className="flex gap-2">
                {customer?.subscription_tier === 'free' && (
                  <button onClick={handleUpgrade} className="btn-primary">Upgrade to Team</button>
                )}
                {customer?.subscription_tier !== 'free' && (
                  <button onClick={handleManageBilling} className="btn-secondary">Manage Billing</button>
                )}
              </div>
            </div>
          </div>

          {/* AWS Configuration */}
          <div className="card">
            <h2 className="text-xl font-bold mb-4">AWS Configuration</h2>
            {tenant ? (
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">External ID</label>
                  <div className="flex items-center gap-2">
                    <input 
                      type="text" 
                      value={tenant.external_id} 
                      readOnly 
                      className="flex-1 px-3 py-2 border border-gray-300 rounded-md bg-gray-50 font-mono text-sm"
                    />
                    <button onClick={() => navigator.clipboard.writeText(tenant.external_id)} className="btn-secondary">Copy</button>
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-2">CloudFormation Setup</label>
                  <a 
                    href={cfnLaunchUrl} 
                    target="_blank" 
                    rel="noopener noreferrer"
                    className="inline-flex items-center px-4 py-2 bg-orange-500 text-white rounded-md hover:bg-orange-600"
                  >
                    🚀 Launch Stack in AWS
                  </a>
                  <p className="text-sm text-gray-500 mt-2">
                    This will create an IAM role in your AWS account that AssumeBound can assume
                  </p>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Role ARN</label>
                  <input 
                    type="text" 
                    value={tenant.role_arn || ''} 
                    placeholder="arn:aws:iam::123456789012:role/AssumeBound-Role"
                    className="w-full px-3 py-2 border border-gray-300 rounded-md"
                  />
                </div>
              </div>
            ) : (
              <p className="text-gray-600">Loading configuration...</p>
            )}
          </div>

          {/* API Keys */}
          <div className="card">
            <h2 className="text-xl font-bold mb-4">API Keys</h2>
            {newApiKey && (
              <div className="mb-4 p-4 bg-yellow-50 border border-yellow-200 rounded-md">
                <p className="font-semibold mb-2">⚠️ Save this API key - it won't be shown again:</p>
                <code className="block bg-gray-900 text-green-400 p-3 rounded font-mono text-sm break-all">
                  {newApiKey}
                </code>
              </div>
            )}
            <div className="flex gap-2 mb-4">
              <input
                type="text"
                placeholder="Key name (e.g., Production CI/CD)"
                value={newKeyName}
                onChange={(e) => setNewKeyName(e.target.value)}
                className="flex-1 px-3 py-2 border border-gray-300 rounded-md"
              />
              <button onClick={createApiKey} disabled={!newKeyName} className="btn-primary">
                Create Key
              </button>
            </div>
            <div className="space-y-2">
              {apiKeys.map((key) => (
                <div key={key.api_key_id} className="flex items-center justify-between p-3 border border-gray-200 rounded-md">
                  <div>
                    <p className="font-medium">{key.name}</p>
                    <p className="text-sm text-gray-500">Created: {new Date(key.created_at).toLocaleDateString()}</p>
                  </div>
                  <span className={`px-2 py-1 text-xs rounded ${key.revoked ? 'bg-red-100 text-red-800' : 'bg-green-100 text-green-800'}`}>
                    {key.revoked ? 'Revoked' : 'Active'}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
