import AWS from 'aws-sdk';

export async function sendPasswordResetEmail(email: string, token: string): Promise<void> {
  const baseUrl = process.env.NEXT_PUBLIC_BASE_URL || 'http://localhost:3000';
  const link = `${baseUrl}/reset-password?token=${encodeURIComponent(token)}`;
  const from = process.env.SES_FROM;
  if (!from) {
    console.log(`Password reset for ${email}: ${link}`);
    return;
  }
  const ses = new AWS.SES({
    region: process.env.AWS_REGION || process.env.AWS_DEFAULT_REGION || 'us-east-1',
  });
  await ses.sendEmail({
    Source: from,
    Destination: { ToAddresses: [email] },
    Message: {
      Subject: { Data: 'Reset your AssumeBound password' },
      Body: {
        Text: { Data: `Reset your AssumeBound password: ${link}` },
      },
    },
  }).promise();
}
