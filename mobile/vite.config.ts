import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Auto-select `/` when building on Cloudflare Workers/Pages CI, or `/mobile/` when served by local Jervis host
const isCloudflareCi = Boolean(process.env.WORKERS_CI || process.env.CF_PAGES || process.env.CLOUDFLARE);
const base = process.env.VITE_BASE_PATH || (isCloudflareCi ? '/' : '/mobile/');

export default defineConfig({
  base,
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8790',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
  },
});
