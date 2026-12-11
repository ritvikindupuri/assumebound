import AWS from 'aws-sdk';

export const dynamodb = new AWS.DynamoDB.DocumentClient({
  region: process.env.AWS_REGION || process.env.AWS_DEFAULT_REGION || 'us-east-1',
});

export function table(envName: string, fallback: string): string {
  return process.env[envName] || fallback;
}
