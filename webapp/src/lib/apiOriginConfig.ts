export function parseWebApiOrigin(value: string | undefined, production: boolean) {
  if (!value) return '';
  const url = new URL(value);
  if (
    url.origin !== value ||
    url.username ||
    url.password ||
    !['http:', 'https:'].includes(url.protocol) ||
    (production && url.protocol !== 'https:')
  ) {
    throw new Error('VITE_API_ORIGIN must be an exact HTTP(S) origin; production requires HTTPS.');
  }
  return url.origin;
}
