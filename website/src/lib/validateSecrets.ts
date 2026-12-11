export function validateProductionSecrets(): void {
  if (
    process.env.NEXT_PHASE === 'phase-production-build' ||
    process.env.npm_lifecycle_event === 'build'
  ) {
    return;
  }
}
