import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { parseWebApiOrigin } from './src/lib/apiOriginConfig';

export default defineConfig(({ mode }) => {
  const origin = parseWebApiOrigin(process.env.VITE_API_ORIGIN, mode === 'production');
  if (
    process.env.PORTFOLIO_BUILD === '1' &&
    (!origin || process.env.VITE_PORTFOLIO_DEMO !== 'true')
  )
    throw Error('Portfolio releases require an explicit API origin and historical snapshot mode.');
  if (process.env.VERCEL === '1' && !origin)
    throw new Error(
      'Set VITE_API_ORIGIN to the reviewed HTTPS HTTP API origin before building on Vercel.',
    );
  return {
    plugins: [react()],
    // Never load the tracked legacy environment files into a browser build.
    envDir: '.config/vite',
    server: {
      host: '127.0.0.1',
      port: 3000,
      proxy: { '/api': process.env.API_PROXY_TARGET || 'http://127.0.0.1:5000' },
    },
    preview: { host: '127.0.0.1', port: 3000, proxy: { '/api': 'http://127.0.0.1:5000' } },
  };
});
