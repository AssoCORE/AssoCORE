import type { NextRequest } from "next/server";

import { apiFetch, readDetail } from "@/lib/api";

// The backend's Server-Sent Events (`GET /realtime/stream`, #216), piped
// unbuffered. proxy.ts doesn't run on /api, so an expired access token comes
// back as a 401: the client then refreshes through /api/auth/refresh and
// reconnects (lib/realtime.ts).
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const TOPIC = /^(feed|poll):[\w-]{1,64}$/;
const MAX_TOPICS = 20;

export async function GET(request: NextRequest) {
  const topics = request.nextUrl.searchParams
    .getAll("topic")
    .filter((t) => TOPIC.test(t))
    .slice(0, MAX_TOPICS);
  const query = new URLSearchParams(topics.map((t) => ["topic", t]));
  const res = await apiFetch(`/realtime/stream?${query}`, {
    signal: request.signal,
    headers: { Accept: "text/event-stream" },
  });
  if (!res.ok || !res.body)
    return Response.json(
      { detail: await readDetail(res) },
      { status: res.status }
    );
  return new Response(res.body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}
