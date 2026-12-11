import { createHash, randomBytes } from 'crypto';

export function generateApiKey(): [string, string] {
  const plaintext = `ab_${randomBytes(32).toString('hex')}`;
  const keyHash = createHash('sha256').update(plaintext).digest('hex');
  return [plaintext, keyHash];
}
