import { NextResponse } from "next/server";

import { apiJson, query } from "@/lib/api";
import { getCurrentUser } from "@/lib/auth/session";
import { isAdmin } from "@/lib/roles";
import type { EventOut, Page, StorageNode, UserOut } from "@/lib/types";

// The global search palette (#98) fans out server-side with the cookie token:
// each section hits an endpoint the caller can already use, and one failing
// section doesn't hide the others. Search terms are personal data: this route
// never logs them.

export const dynamic = "force-dynamic";

type Section<T> = { ok: true; items: T[] } | { ok: false };

export type SearchResults = {
  events: Section<{ id: number; title: string; start_date: string }>;
  files: Section<{ name: string; path: string; is_dir: boolean }>;
  /** Admins only, until F6's member directory (#208) lets everyone search. */
  members?: Section<{
    id: number;
    firstname: string;
    name: string;
    username: string;
  }>;
};

async function section<T, U>(
  load: () => Promise<T>,
  pick: (value: T) => U[]
): Promise<Section<U>> {
  try {
    return { ok: true, items: pick(await load()) };
  } catch {
    return { ok: false };
  }
}

export async function GET(request: Request) {
  const q = new URL(request.url).searchParams.get("q")?.trim() ?? "";
  if (q.length < 2)
    return NextResponse.json({ error: "q too short" }, { status: 400 });

  const user = await getCurrentUser();
  if (!user)
    return NextResponse.json({ error: "unauthenticated" }, { status: 401 });

  const [events, files, members] = await Promise.all([
    section(
      () => apiJson<Page<EventOut>>(`/event/${query({ q, limit: 5 })}`),
      (page) =>
        page.items.map(({ id, title, start_date }) => ({
          id,
          title,
          start_date,
        }))
    ),
    section(
      () => apiJson<StorageNode[]>(`/storage/search${query({ q })}`),
      (nodes) =>
        nodes
          .slice(0, 5)
          .map(({ name, path, is_dir }) => ({ name, path, is_dir }))
    ),
    isAdmin(user)
      ? section(
          () => apiJson<Page<UserOut>>(`/user/${query({ q, limit: 5 })}`),
          // No email or phone in the palette (privacy by default).
          (page) =>
            page.items.map(({ id, firstname, name, username }) => ({
              id,
              firstname,
              name,
              username,
            }))
        )
      : Promise.resolve(undefined),
  ]);

  const body: SearchResults = {
    events,
    files,
    ...(members ? { members } : {}),
  };
  return NextResponse.json(body, { headers: { "Cache-Control": "no-store" } });
}
