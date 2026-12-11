import { randomBytes } from 'crypto';
import { dynamodb, table } from './dynamo';

const TOKEN_TTL_SECONDS = 60 * 60;

function tokensTable(): string {
  return table('VERIFICATION_TOKENS_TABLE', 'assumebound-verification-tokens');
}

export async function createVerificationToken(email: string, type: string): Promise<string> {
  const token = randomBytes(32).toString('base64url');
  const now = Math.floor(Date.now() / 1000);
  await dynamodb.put({
    TableName: tokensTable(),
    Item: {
      token,
      email,
      type,
      created_at: now,
      ttl: now + TOKEN_TTL_SECONDS,
    },
  }).promise();
  return token;
}

export async function verifyToken(token: string, type: string): Promise<string | null> {
  const result = await dynamodb.get({
    TableName: tokensTable(),
    Key: { token },
  }).promise();
  const item = result.Item;
  if (!item || item.type !== type || !item.email) {
    return null;
  }
  if (item.ttl && Number(item.ttl) < Math.floor(Date.now() / 1000)) {
    return null;
  }
  return String(item.email);
}

export async function deleteToken(token: string): Promise<void> {
  await dynamodb.delete({
    TableName: tokensTable(),
    Key: { token },
  }).promise();
}
