"use client";

import { MessageSquarePlus, MessagesSquare } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import {
  GroupSettingsSheet,
  NewConversationDialog,
} from "@/components/custom/conversation-dialogs";
import { ConversationList } from "@/components/custom/conversation-list";
import { NotWired } from "@/components/custom/not-wired";
import { ThreadView } from "@/components/custom/thread-view";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useRealtime } from "@/hooks/use-realtime";
import { mockConversations } from "@/lib/mock/messages";
import { hasRole, isAdmin, ROLE_STAFF } from "@/lib/roles";
import type { ConversationOut } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * Conversation list and thread side by side; one pane at a time on mobile.
 * The open conversation lives in `?c=` so it survives a reload and can be linked
 * from notifications and event pages.
 */
export function MessagesView({ initialId }: { initialId: number | null }) {
  const me = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [conversations, setConversations] = useState<ConversationOut[] | null>(
    null
  );
  const [selected, setSelected] = useState<number | null>(initialId);
  const [creating, setCreating] = useState(false);
  const [settings, setSettings] = useState(false);
  const [version, setVersion] = useState(0);

  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    mockConversations({
      id: me.id,
      admin: isAdmin(me),
      staff: hasRole(me, ROLE_STAFF),
    }).then((list) => {
      if (live) setConversations(list);
    });
    return () => {
      live = false;
    };
  }, [me, version]);

  useRealtime(["conversation"], refresh, refresh);

  function select(id: number | null) {
    setSelected(id);
    router.replace(id ? `${pathname}?c=${id}` : pathname, { scroll: false });
  }

  const current = conversations?.find((c) => c.id === selected) ?? null;

  return (
    <Card className="grid h-[calc(100dvh-7rem)] min-h-96 grid-cols-1 gap-0 overflow-hidden p-0 md:grid-cols-[20rem_minmax(0,1fr)]">
      <aside
        className={cn(
          "flex min-h-0 flex-col border-r",
          current && "hidden md:flex"
        )}
      >
        <header className="flex items-center gap-2 border-b px-3 py-2">
          <h1 className="flex-1 font-semibold">Messages</h1>
          <NotWired issue={237} />
          <Button
            size="icon"
            variant="ghost"
            aria-label="Nouvelle conversation"
            onClick={() => setCreating(true)}
          >
            <MessageSquarePlus />
          </Button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {conversations === null ? (
            <div className="flex flex-col gap-2 p-3">
              <Skeleton className="h-12" />
              <Skeleton className="h-12" />
              <Skeleton className="h-12" />
            </div>
          ) : (
            <ConversationList
              conversations={conversations}
              selected={selected}
              meId={me.id}
              onSelect={select}
            />
          )}
        </div>
      </aside>

      <div className={cn("min-h-0", !current && "hidden md:block")}>
        {current ? (
          <ThreadView
            key={current.id}
            conversation={current}
            onBack={() => select(null)}
            onOpenSettings={() => setSettings(true)}
            onActivity={refresh}
          />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-muted-foreground">
            <MessagesSquare className="size-10" />
            <p className="text-sm">Choisissez une conversation.</p>
          </div>
        )}
      </div>

      <NewConversationDialog
        open={creating}
        onOpenChange={setCreating}
        onCreated={(id) => {
          setCreating(false);
          refresh();
          select(id);
        }}
      />
      {current?.kind === "group" && (
        <GroupSettingsSheet
          key={current.id}
          conversation={current}
          open={settings}
          onOpenChange={setSettings}
          onChanged={refresh}
          onLeft={() => {
            setSettings(false);
            select(null);
            refresh();
          }}
        />
      )}
    </Card>
  );
}
