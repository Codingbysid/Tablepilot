import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailers",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
  "content-encoding",
]);

function proxyTarget(): string {
  return (process.env.API_PROXY_TARGET || "http://localhost:8000").replace(/\/$/, "");
}

function copyRequestHeaders(req: NextRequest): Headers {
  const headers = new Headers();
  const wantsStream = (req.headers.get("accept") || "").includes("text/event-stream");
  req.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (HOP_BY_HOP.has(lower)) return;
    // Compressed SSE cannot be flushed event-by-event through the proxy.
    if (wantsStream && lower === "accept-encoding") return;
    headers.set(key, value);
  });
  if (wantsStream) {
    headers.set("accept-encoding", "identity");
  }
  return headers;
}

function copyResponseHeaders(upstream: Response): Headers {
  const headers = new Headers();
  upstream.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (HOP_BY_HOP.has(lower) || lower === "set-cookie") {
      return;
    }
    headers.append(key, value);
  });
  const cookies =
    typeof upstream.headers.getSetCookie === "function" ? upstream.headers.getSetCookie() : [];
  for (const cookie of cookies) {
    headers.append("set-cookie", cookie);
  }
  return headers;
}

async function proxy(req: NextRequest, path: string[]): Promise<NextResponse> {
  const search = new URL(req.url).search;
  const dest = `${proxyTarget()}/v1/${path.join("/")}${search}`;
  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  let upstream: Response;
  try {
    upstream = await fetch(dest, {
      method: req.method,
      headers: copyRequestHeaders(req),
      body: hasBody ? await req.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
      signal: req.signal,
    });
  } catch (err) {
    if (req.signal.aborted || (err instanceof Error && err.name === "AbortError")) {
      return new NextResponse(null, { status: 499 });
    }
    throw err;
  }
  const headers = copyResponseHeaders(upstream);
  const contentType = upstream.headers.get("content-type") || "";
  if (contentType.includes("text/event-stream")) {
    headers.set("Content-Type", "text/event-stream; charset=utf-8");
    headers.set("Cache-Control", "no-cache, no-transform");
    headers.set("X-Accel-Buffering", "no");
    headers.delete("content-encoding");
    headers.delete("content-length");
  }
  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers,
  });
}

type RouteContext = { params: Promise<{ path: string[] }> };

async function handle(req: NextRequest, ctx: RouteContext): Promise<NextResponse> {
  const { path } = await ctx.params;
  return proxy(req, path);
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
export const OPTIONS = handle;
