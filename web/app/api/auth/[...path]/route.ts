import { resolveBackendApiBase } from "@/lib/backend-runtime-config";
import { prepareBackendForwardHeaders } from "@/lib/backend-forward";

const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "content-encoding",
  "content-length",
  "expect",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);

async function proxy(request: Request): Promise<Response> {
  const apiBaseUrl = resolveBackendApiBase();
  const incomingUrl = new URL(request.url);
  const upstreamUrl = new URL(incomingUrl.pathname + incomingUrl.search, apiBaseUrl);

  const headers = prepareBackendForwardHeaders(request.headers);
  for (const name of HOP_BY_HOP_HEADERS) headers.delete(name);
  headers.delete("host");

  const init: RequestInit & { duplex?: "half" } = {
    method: request.method,
    headers,
    redirect: "manual",
    signal: request.signal,
  };
  if (request.body !== null && request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
    init.duplex = "half";
  }

  const upstream = await fetch(upstreamUrl, init);

  const responseHeaders = new Headers(upstream.headers);
  for (const name of HOP_BY_HOP_HEADERS) responseHeaders.delete(name);

  // Preserve every Set-Cookie individually; merging them into one header (which
  // undici/Headers does by default) breaks multi-cookie responses. The Next.js
  // middleware rewrite dropped these, so the App Router handler forwards them
  // explicitly.
  const setCookies = upstream.headers.getSetCookie?.() ?? [];
  if (setCookies.length) {
    responseHeaders.delete("set-cookie");
    for (const value of setCookies) responseHeaders.append("set-cookie", value);
  }

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  });
}

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export function GET(request: Request) {
  return proxy(request);
}
export function POST(request: Request) {
  return proxy(request);
}
export function PUT(request: Request) {
  return proxy(request);
}
export function PATCH(request: Request) {
  return proxy(request);
}
export function DELETE(request: Request) {
  return proxy(request);
}
export function OPTIONS(request: Request) {
  return proxy(request);
}