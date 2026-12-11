import bcrypt from 'bcryptjs';
import { randomBytes } from 'crypto';

const ROUNDS = 10;

export async function hashPassword(password: string): Promise<string> {
  return bcrypt.hash(password, ROUNDS);
}

export async function verifyPassword(password: string, passwordHash: string): Promise<boolean> {
  return bcrypt.compare(password, passwordHash);
}

export function generateExternalId(): string {
  return randomBytes(32).toString('base64url');
}
