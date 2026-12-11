import { dynamodb, table } from './dynamo';

function rateLimitTable(): string {
  return table('RATE_LIMITS_TABLE', 'assumebound-rate-limits');
}

export async function checkRateLimit(
  key: string,
  max: number,
  windowSeconds: number,
): Promise<boolean> {
  try {
    const now = Math.floor(Date.now() / 1000);
    const existing = await dynamodb.get({
      TableName: rateLimitTable(),
      Key: { limit_key: key },
    }).promise();
    const item = existing.Item;
    if (!item || now - Number(item.window_start) >= windowSeconds) {
      await dynamodb.put({
        TableName: rateLimitTable(),
        Item: {
          limit_key: key,
          count: 1,
          window_start: now,
          ttl: now + windowSeconds,
        },
      }).promise();
      return true;
    }
    if (Number(item.count) >= max) {
      return false;
    }
    await dynamodb.update({
      TableName: rateLimitTable(),
      Key: { limit_key: key },
      UpdateExpression: 'ADD #count :one',
      ExpressionAttributeNames: { '#count': 'count' },
      ExpressionAttributeValues: { ':one': 1 },
    }).promise();
    return true;
  } catch (error) {
    console.error('Rate limit check failed open:', error);
    return true;
  }
}
