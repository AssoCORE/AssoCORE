"use server";

import { type ActionResult, apiJson, toActionError } from "@/lib/api";
import type {
  CommentOut,
  EventOut,
  FeedPost,
  MemberCard,
  Page,
  PollOut,
  PostCreate,
  PostImageOut,
  PostOut,
  RevisionOut,
} from "@/lib/types";

// The activity feed (#222). Client components refresh their own state.

async function run<T>(call: () => Promise<T>): Promise<ActionResult<T>> {
  try {
    return { ok: true, data: await call() } as ActionResult<T>;
  } catch (err) {
    return toActionError(err);
  }
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
});

/**
 * Automatic entries carry only an ID: the event's or poll's title and date
 * come from their own routes, which apply the caller's access.
 */
async function enrich(posts: PostOut[]): Promise<FeedPost[]> {
  return Promise.all(
    posts.map(async (p) => {
      const [event, poll] = await Promise.all([
        p.event_id
          ? apiJson<EventOut>(`/event/${p.event_id}`).catch(() => null)
          : null,
        p.poll_id
          ? apiJson<PollOut>(`/poll/${p.poll_id}`).catch(() => null)
          : null,
      ]);
      return {
        ...p,
        event: event
          ? { id: event.id, title: event.title, start_date: event.start_date }
          : null,
        poll: poll
          ? { id: poll.id, question: poll.question, closes_at: poll.closes_at }
          : null,
      };
    })
  );
}

const one = async (p: PostOut) => (await enrich([p]))[0];

export async function listFeed(offset: number, limit: number) {
  return run(async () => {
    const page = await apiJson<Page<PostOut>>(
      `/feed/?offset=${offset}&limit=${limit}`
    );
    return { ...page, items: await enrich(page.items) };
  });
}

export async function createPost(body: PostCreate) {
  return run(async () =>
    one(await apiJson<PostOut>("/feed/", json("POST", body)))
  );
}

export async function updatePost(id: number, body: PostCreate) {
  return run(async () =>
    one(await apiJson<PostOut>(`/feed/${id}`, json("PUT", body)))
  );
}

export async function deletePost(id: number) {
  return run(() => apiJson<void>(`/feed/${id}`, { method: "DELETE" }));
}

export async function setPinned(id: number, pinned: boolean) {
  return run(async () =>
    one(
      await apiJson<PostOut>(`/feed/${id}/pin`, {
        method: pinned ? "POST" : "DELETE",
      })
    )
  );
}

/** An image for a post not written yet; unused ones expire after a day. */
export async function uploadDraftImage(form: FormData) {
  return run(() =>
    apiJson<PostImageOut>("/feed/images", { method: "POST", body: form })
  );
}

export async function setReaction(postId: number, key: string, on: boolean) {
  return run(async () => {
    await apiJson<void>(`/feed/${postId}/reactions/${key}`, {
      method: on ? "PUT" : "DELETE",
    });
    return one(await apiJson<PostOut>(`/feed/${postId}`));
  });
}

/** Who reacted, for the tooltip: the first names only. */
export async function reactionNames(postId: number, key: string) {
  return run(async () => {
    const page = await apiJson<Page<MemberCard>>(
      `/feed/${postId}/reactions/${key}?limit=20`
    );
    return {
      names: page.items.map((m) => `${m.firstname} ${m.name}`),
      total: page.total,
    };
  });
}

export async function listComments(postId: number) {
  return run(
    async () =>
      (await apiJson<Page<CommentOut>>(`/feed/${postId}/comments?limit=200`))
        .items
  );
}

export async function addComment(postId: number, body: string) {
  return run(() =>
    apiJson<CommentOut>(`/feed/${postId}/comments`, json("POST", { body }))
  );
}

export async function editComment(id: number, body: string) {
  return run(() =>
    apiJson<CommentOut>(`/feed/comment/${id}`, json("PUT", { body }))
  );
}

export async function deleteComment(id: number) {
  return run(() => apiJson<void>(`/feed/comment/${id}`, { method: "DELETE" }));
}

export async function commentRevisions(id: number) {
  return run(
    async () =>
      (
        await apiJson<Page<RevisionOut>>(
          `/feed/comment/${id}/revisions?limit=50`
        )
      ).items
  );
}
