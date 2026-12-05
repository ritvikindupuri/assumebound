/**
 * Next.js instrumentation file - runs once on server startup.
 * https://nextjs.org/docs/app/building-your-application/optimizing/instrumentation
 */

export async function register() {
  if (process.env.NEXT_RUNTIME === 'nodejs') {
    const { validateProductionSecrets } = await import('./lib/validateSecrets');
    validateProductionSecrets();
  }
}
