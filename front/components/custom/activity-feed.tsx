"use client";

import { Newspaper, PenSquare } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { NotWired } from "@/components/custom/not-wired";
import { PostCard } from "@/components/custom/post-card";
import { PostComposer } from "@/components/custom/post-composer";
import { SectionCard } from "@/components/custom/section-card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useRealtime } from "@/hooks/use-realtime";
import { mockFeedPage, mockSave, mockToggleReaction } from "@/lib/mock/feed";
import {
  hasRole,
  isAdmin,
  ROLE_ADMIN,
  ROLE_COMMUNICATION,
  ROLE_STAFF,
} from "@/lib/roles";
import type { PostOut } from "@/lib/types";

const PAGE_SIZE = 5;

/** Pinned first, then newest, as `GET /feed/` orders them. */
function sortFeed(posts: PostOut[]) {
  return [...posts].sort(
    (a, b) =>
      Number(b.pinned) - Number(a.pinned) ||
      b.created_at.localeCompare(a.created_at)
  );
}

/** The home page's activity feed (#223), with its composer and menus. */
export function ActivityFeed() {
  const me = useAuth();
  const canWrite = hasRole(me, ROLE_STAFF, ROLE_COMMUNICATION, ROLE_ADMIN);
  const canModerate = hasRole(me, ROLE_COMMUNICATION, ROLE_ADMIN);
  const [posts, setPosts] = useState<PostOut[] | null>(null);
  const [total, setTotal] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [composer, setComposer] = useState<{ post?: PostOut } | null>(null);

  const reload = useCallback(async () => {
    const page = await mockFeedPage(0, PAGE_SIZE);
    setPosts(page.items);
    setTotal(page.total);
  }, []);

  useEffect(() => {
    let live = true;
    mockFeedPage(0, PAGE_SIZE).then((page) => {
      if (!live) return;
      setPosts(page.items);
      setTotal(page.total);
    });
    return () => {
      live = false;
    };
  }, []);

  // `post.*` hints arrive from #216; the stream doesn't replay, so reconnects refetch too.
  useRealtime(
    ["feed"],
    () => void reload(),
    () => void reload()
  );

  async function loadMore() {
    setLoadingMore(true);
    const page = await mockFeedPage(posts?.length ?? 0, PAGE_SIZE);
    setPosts((cur) => [...(cur ?? []), ...page.items]);
    setTotal(page.total);
    setLoadingMore(false);
  }

  function replace(updated: PostOut) {
    setPosts((cur) =>
      sortFeed((cur ?? []).map((p) => (p.id === updated.id ? updated : p)))
    );
  }

  return (
    <SectionCard
      className="h-full"
      title={
        <span className="flex flex-1 flex-wrap items-center gap-2">
          Fil de l’association
          <NotWired issue={222} />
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
              onReact={async (emoji) =>
                replace(await mockToggleReaction(post, emoji))
              }
              onEdit={() => setComposer({ post })}
              onTogglePin={async () =>
                replace(await mockSave({ ...post, pinned: !post.pinned }))
              }
              onDelete={async () => {
                if (!window.confirm("Supprimer cette publication ?")) return;
                await mockSave(null);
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
          const saved = await mockSave<PostOut>({
            ...(base ?? {
              id: -Date.now(),
              kind: "post",
              author: {
                id: me.id,
                firstname: me.firstname,
                name: me.name,
                username: me.username,
              },
              pinned: false,
              event: null,
              poll: null,
              newsletter: null,
              reactions: [],
              comment_count: 0,
              created_at: new Date().toISOString(),
              edited_at: null,
            }),
            ...body,
            images: images.map(({ id, url, alt }) => ({ id, url, alt })),
            edited_at: base ? new Date().toISOString() : null,
          });
          if (base) replace(saved);
          else {
            setPosts((cur) => sortFeed([saved, ...(cur ?? [])]));
            setTotal((t) => t + 1);
          }
          setComposer(null);
        }}
      />
    </SectionCard>
  );
}
