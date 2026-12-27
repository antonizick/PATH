// One origin for the built frontend (Phase 09, spec §10.2 R7).
//
// The browser only ever talks to one origin: /api and /media are relative
// URLs (lib/api.ts, PUBLIC_API_BASE blank). In development Vite's proxy
// forwards them (vite.config.ts); on server profiles Caddy routes them to the
// backend before they reach this server. On the `local` profile nothing sits
// in front of `node build`, so this hook forwards them, streaming both ways
// (uploads, SSE answers, ranged audio). deploy.sh sets API_PROXY_TARGET; when
// it is unset the hook does nothing.
// aivu: a plain fetch proxy, no websocket upgrade (PATH has no websockets);
// add one only if a feature needs it.
import type { Handle } from '@sveltejs/kit';
import { env } from '$env/dynamic/private';

const HOP_BY_HOP = [
  'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
  'te', 'trailer', 'transfer-encoding', 'upgrade', 'host',
  // undici's fetch refuses it (curl sends it on large uploads).
  'expect',
  // Ask the backend for identity encoding: fetch() would decompress the body
  // but keep the header, and the browser would then decode it twice.
  'accept-encoding'
];

function proxied(pathname: string): boolean {
  return pathname === '/api' || pathname.startsWith('/api/') || pathname.startsWith('/media/');
}

export const handle: Handle = async ({ event, resolve }) => {
  const target = env.API_PROXY_TARGET;
  const { pathname, search } = event.url;
  if (!target || !proxied(pathname)) return resolve(event);

  const req = event.request;
  const headers = new Headers(req.headers);
  for (const h of HOP_BY_HOP) headers.delete(h);
  // The backend's login lockout counts failures per client address; uvicorn
  // trusts X-Forwarded-For from loopback, which is where this server is.
  headers.set('x-forwarded-for', event.getClientAddress());
  headers.set('x-forwarded-proto', event.url.protocol.replace(':', ''));
  headers.set('x-forwarded-host', event.url.host);

  const hasBody = req.method !== 'GET' && req.method !== 'HEAD';
  let res: Response;
  try {
    res = await fetch(target + pathname + search, {
      method: req.method,
      headers,
      body: hasBody ? req.body : undefined,
      redirect: 'manual',
      signal: req.signal,
      // Node needs this to stream a request body.
      ...(hasBody ? { duplex: 'half' } : {})
    } as RequestInit);
  } catch (err) {
    if ((err as Error).name === 'AbortError') return new Response(null, { status: 499 });
    console.error(`proxy ${req.method} ${pathname} failed:`, (err as Error).message);
    return new Response(JSON.stringify({ detail: 'PATH backend is not reachable' }), {
      status: 502,
      headers: { 'content-type': 'application/json' }
    });
  }
  const out = new Headers(res.headers);
  for (const h of HOP_BY_HOP) out.delete(h);
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers: out });
};
