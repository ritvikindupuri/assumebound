import { useEffect, useState } from 'react';

type Customer = {
  customer_id: string;
  email: string;
  name: string;
  subscription_tier: string;
};

export function useAuth() {
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetch('/api/auth/me', { credentials: 'include' })
      .then(async (response) => {
        if (!response.ok) {
          return null;
        }
        const data = await response.json();
        return data.customer as Customer;
      })
      .catch(() => null)
      .then((value) => {
        if (!cancelled) {
          setCustomer(value);
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const logout = async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
    sessionStorage.removeItem('csrf_token');
    setCustomer(null);
    window.location.href = '/login';
  };

  return { customer, loading, logout };
}

export async function authenticatedFetch(input: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  const csrf = sessionStorage.getItem('csrf_token');
  if (csrf) {
    headers.set('x-csrf-token', csrf);
  }
  return fetch(input, { ...init, headers, credentials: 'include' });
}
