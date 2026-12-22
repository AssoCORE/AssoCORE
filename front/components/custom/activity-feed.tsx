"use client";

import { Newspaper, PenSquare } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { PostCard } from "@/components/custom/post-card";
import {
  type DraftImage,
  PostComposer,
} from "@/components/custom/post-composer";
import { SectionCard } from "@/components/custom/section-card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useRealtime } from "@/hooks/use-realtime";
import {
  createPost,
  deletePost,
  listFeed,
  setPinned,
  setReaction,
  updatePost,
  uploadDraftImage,
} from "@/lib/actions/feed";
import {
  hasRole,
  isAdmin,
  ROLE_ADMIN,
  ROLE_COMMUNICATION,
  ROLE_STAFF,
} from "@/lib/roles";
import { type FeedPost, type PostCreate, REACTIONS } from "@/lib/types";

const PAGE_SIZE = 5;

/** Pinned first, then newest, as `GET /feed/` orders them. */
function sortFeed(posts: FeedPost[]) {
  return [...posts].sort(
    (a, b) =>
      Number(b.pinned) - Number(a.pinned) ||
      b.created_at.localeCompare(a.created_at)
  );
}

/**
 * Uploads the images picked locally, in order, and returns every image ID in
 * the composer's order, or the first error.
 */
async function uploadImages(images: DraftImage[]): Promise<number[] | string> {
  const ids: number[] = [];
  for (const img of images) {
    if (!img.file) {
      ids.push(img.id);
      continue;
    }
    const form = new FormData();
    form.append("file", img.file);
    const res = await uploadDraftImage(form);
    if (!res.ok) return `${img.alt} : ${res.error}`;
    ids.push(res.data.id);
  }
  return ids;
}

/** The home page's activity feed (#223), with its composer and menus. */
export function ActivityFeed() {
  const me = useAuth();
  const canWrite = hasRole(me, ROLE_STAFF, ROLE_COMMUNICATION, ROLE_ADMIN);
  const canModerate = hasRole(me, ROLE_COMMUNICATION, ROLE_ADMIN);
  const [posts, setPosts] = useState<FeedPost[] | null>(null);
  const [total, setTotal] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [composer, setComposer] = useState<{ post?: FeedPost } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const apply = useCallback((res: Awaited<ReturnType<typeof listFeed>>) => {
    if (!res.ok) {
      setPosts((cur) => cur ?? []);
      setError(res.error);
      return;
    }
    setError(null);
    setPosts(res.data.items);
    setTotal(res.data.total);
  }, []);

  // Refetches as many posts as are shown, so a hint doesn't shrink the list.
  const reload = useCallback(
    async (count = PAGE_SIZE) =>
      apply(await listFeed(0, Math.max(count, PAGE_SIZE))),
    [apply]
  );

  useEffect(() => {
    let live = true;
    listFeed(0, PAGE_SIZE).then((res) => live && apply(res));
    return () => {
      live = false;
    };
  }, [apply]);

  const shown = posts?.length ?? 0;

  // `post.*` hints arrive from #216; the stream doesn't replay, so reconnects refetch too.
  useRealtime(
    ["feed"],
    () => void reload(shown),
    () => void reload(shown)
  );

  async function loadMore() {
    setLoadingMore(true);
    const res = await listFeed(shown, PAGE_SIZE);
    setLoadingMore(false);
    if (!res.ok) return setError(res.error);
    const page = res.data;
    setPosts((cur) => {
      const have = new Set((cur ?? []).map((p) => p.id));
      return [...(cur ?? []), ...page.items.filter((p) => !have.has(p.id))];
    });
    setTotal(page.total);
  }

  function replace(updated: FeedPost) {
    setPosts((cur) =>
      sortFeed((cur ?? []).map((p) => (p.id === updated.id ? updated : p)))
    );
  }

  return (
    <SectionCard
      title={
        <span className="flex flex-1 flex-wrap items-center gap-2">
          Fil de l’association
          {canWrite && (
            <Button
              size="sm"
              className="ml-auto"
              onClick={() => setComposer({})}
            >
              <PenSquare />
              Publier
            </Button>
          )}
        </span>
      }
      icon={<Newspaper className="size-4 text-primary" />}
    >
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {posts === null ? (
        <>
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-32 w-full" />
        </>
      ) : posts.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          Aucune publication pour le moment.
        </p>
      ) : (
        <>
          {posts.map((post) => (
            <PostCard
              key={post.id}
              post={post}
              canEdit={post.author?.id === me.id || canModerate}
              canModerate={canModerate || isAdmin(me)}
              onReact={async (emoji) => {
                // Shown at once, then replaced by the server's counts (or
                // put back if the call failed).
                const on = !post.my_reactions.includes(emoji);
                replace(withReaction(post, emoji, on));
                const res = await setReaction(post.id, REACTIONS[emoji], on);
                if (res.ok) replace(res.data);
                else {
                  replace(post);
                  setError(res.error);
                }
              }}
              onEdit={() => setComposer({ post })}
              onTogglePin={async () => {
                const res = await setPinned(post.id, !post.pinned);
                if (res.ok) replace(res.data);
                else setError(res.error);
              }}
              onDelete={async () => {
                if (!window.confirm("Supprimer cette publication ?")) return;
                const res = await deletePost(post.id);
                if (!res.ok) return setError(res.error);
                setPosts((cur) => (cur ?? []).filter((p) => p.id !== post.id));
                setTotal((t) => t - 1);
              }}
            />
          ))}
          {posts.length < total && (
            <Button
              variant="outline"
              onClick={loadMore}
              disabled={loadingMore}
              className="self-center"
            >
              {loadingMore ? "Chargement…" : "Voir plus"}
            </Button>
          )}
        </>
      )}

      <PostComposer
        open={composer !== null}
        onOpenChange={(v) => !v && setComposer(null)}
        post={composer?.post}
        onSubmit={async (body, images) => {
          const base = composer?.post;
          const ids = await uploadImages(images);
          if (typeof ids === "string") return ids;
          const input: PostCreate = { ...body, image_ids: ids };
          const res = base
            ? await updatePost(base.id, input)
            : await createPost(input);
          if (!res.ok) return res.error;
          const saved = res.data;
          if (base) replace(saved);
          else {
            setPosts((cur) => sortFeed([saved, ...(cur ?? [])]));
            setTotal((t) => t + 1);
          }
          setComposer(null);
          return null;
        }}
      />
    </SectionCard>
  );
}

/** The post as it is once `emoji` is added (`on`) or removed for the caller. */
function withReaction<P extends FeedPost>(
  post: P,
  emoji: string,
  on: boolean
): P {
  const count = (post.reactions[emoji] ?? 0) + (on ? 1 : -1);
  const reactions = { ...post.reactions, [emoji]: count };
  if (count <= 0) delete reactions[emoji];
  return {
    ...post,
    reactions,
    my_reactions: on
      ? [...post.my_reactions, emoji]
      : post.my_reactions.filter((e) => e !== emoji),
  };
}
