import adapter from '@sveltejs/adapter-node';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
const config = {
  preprocess: vitePreprocess(),
  kit: {
    adapter: adapter(),
    // SvelteKit's own form CSRF check is off: this app has no form actions or
    // +server endpoints, and every POST that reaches the Node server is an
    // /api call proxied to the backend (src/hooks.server.ts), which does its
    // own authentication and Origin checks. Left on, the check compares the
    // browser's Origin with an origin adapter-node guesses (https unless ORIGIN
    // is set), so every upload on a plain-http local install got a 403.
    // If you add form actions, revisit this (Phase 09, ADR-0030).
    csrf: { trustedOrigins: ['*'] }
  }
};

export default config;
