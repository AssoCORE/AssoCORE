import { cookies } from "next/headers";
import {
  ACCESS_COOKIE,
  accessCookieOptions,
  REFRESH_COOKIE,
  refreshCookieOptions,
} from "@/lib/auth/cookies";
import type { TokenPair } from "@/lib/auth/types";
import { backendFetch } from "@/lib/backend";

// Accepting an invitation creates the account and returns a token pair, so the
// invitee is logged in at once: the cookies are set here, as in /api/auth/login.
export async function POST(
  request: Request,
  { params }: { params: Promise<{ token: string }> }
) {
  const { token } = await params;
  const res = await backendFetch(
    `/public/invitation/${encodeURIComponent(token)}/accept`,
    { method: "POST", body: JSON.stringify(await request.json()) }
  );

  if (res.status !== 201) {
    const detail = await res.json().catch(() => ({ detail: "Unknown error" }));
    return Response.json(detail, { status: res.status });
  }

  const tokens: TokenPair = await res.json();
  const store = await cookies();
  store.set(
    ACCESS_COOKIE,
    tokens.access_token,
    accessCookieOptions(tokens.expires_in)
  );
  store.set(REFRESH_COOKIE, tokens.refresh_token, refreshCookieOptions());

  return Response.json({ ok: true });
}
