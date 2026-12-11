import { randomBytes } from 'crypto';
import { dynamodb, table } from './dynamo';

const SESSION_SECONDS = 7 * 24 * 60 * 60;

export type SessionCookieOptions = {
  httpOnly: boolean;
  secure: boolean;
  sameSite: 'Lax';
  path: string;
  maxAge: number;
};

export type SessionRecord = {
  session_id: string;
  customer_id: string;
  email: string;
  csrf_token: string;
  created_at: number;
  expires_at: string;
  ttl: number;
};

function sessionsTable(): string {
  return table('SESSIONS_TABLE', 'assumebound-sessions');
}

export function getSessionCookieOptions(): SessionCookieOptions {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === 'production',
    sameSite: 'Lax',
    path: '/',
    maxAge: SESSION_SECONDS,
  };
}

export function serializeSessionCookie(
  name: string,
  value: string,
  options: SessionCookieOptions,
): string {
  const parts = [
    `${name}=${encodeURIComponent(value)}`,
    `Path=${options.path}`,
    `Max-Age=${options.maxAge}`,
    `SameSite=${options.sameSite}`,
  ];
  if (options.httpOnly) {
    parts.push('HttpOnly');
  }
  if (options.secure) {
    parts.push('Secure');
  }
  return parts.join('; ');
}

export function parseSessionCookie(cookieHeader?: string): string | null {
  if (!cookieHeader) {
    return null;
  }
  for (const part of cookieHeader.split(';')) {
    const [rawName, ...rest] = part.trim().split('=');
    if (rawName === 'session_id' && rest.length > 0) {
      const value = decodeURIComponent(rest.join('='));
      return value || null;
    }
  }
  return null;
}

export async function createSession(customerId: string, email: string): Promise<SessionRecord> {
  const now = Date.now();
  const session: SessionRecord = {
    session_id: randomBytes(32).toString('hex'),
    customer_id: customerId,
    email,
    csrf_token: randomBytes(32).toString('hex'),
    created_at: now,
    expires_at: new Date(now + SESSION_SECONDS * 1000).toISOString(),
    ttl: Math.floor(now / 1000) + SESSION_SECONDS,
  };
  await dynamodb.put({
    TableName: sessionsTable(),
    Item: session,
  }).promise();
  return session;
}

export async function getSession(sessionId: string): Promise<SessionRecord | null> {
  const result = await dynamodb.get({
    TableName: sessionsTable(),
    Key: { session_id: sessionId },
  }).promise();
  const item = result.Item as SessionRecord | undefined;
  if (!item) {
    return null;
  }
  if (item.expires_at && Date.now() >= Date.parse(item.expires_at)) {
    return null;
  }
  return item;
}

export async function deleteSession(sessionId: string): Promise<void> {
  await dynamodb.delete({
    TableName: sessionsTable(),
    Key: { session_id: sessionId },
  }).promise();
}
