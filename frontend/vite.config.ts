import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

// Development server only (`./deploy.sh serve --dev`, `./deploy.sh frontend`).
// Installs run the built server (`node build`), see src/hooks.server.ts.
const BACKEND_PORT = process.env.BACKEND_PORT ?? '8110';
const FRONTEND_PORT = Number(process.env.FRONTEND_PORT ?? '8111');
// Loopback unless BIND_HOST says otherwise (S1).
const HOST = process.env.BIND_HOST ?? '127.0.0.1';
// Extra host names the dev server answers to besides localhost, comma-separated
// (a leading dot allows subdomains, e.g. ".example.net"). Blank = localhost only.
const ALLOWED_HOSTS = (process.env.ALLOWED_HOSTS ?? '')
  .split(',')
  .map((h) => h.trim())
  .filter(Boolean);

export default defineConfig({
  plugins: [sveltekit()],
  server: {
    port: FRONTEND_PORT,
    host: HOST,
    allowedHosts: ALLOWED_HOSTS,
    proxy: {
      '/api': { target: `http://127.0.0.1:${BACKEND_PORT}`, changeOrigin: true },
      '/media': { target: `http://127.0.0.1:${BACKEND_PORT}`, changeOrigin: true }
    }
  }
});
