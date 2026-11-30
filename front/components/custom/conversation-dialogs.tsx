"use client";

import { LogOut, UserMinus, X } from "lucide-react";
import { useId, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { MemberSearch } from "@/components/custom/member-search";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  mockCreateGroup,
  mockOpenDirect,
  mockUpdateGroup,
} from "@/lib/mock/messages";
import { fullName, initialsOf, isAdmin } from "@/lib/roles";
import type { ConversationOut, MemberCard } from "@/lib/types";

function useViewer() {
  const me = useAuth();
  return {
    id: me.id,
    admin: isAdmin(me),
    staff: false,
    card: {
      id: me.id,
      firstname: me.firstname,
      name: me.name,
      username: me.username,
    },
  };
}

/**
 * One person → a direct message (reopened if it exists); several → a group,
 * which needs a name (#242).
 */
export function NewConversationDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (id: number) => void;
}) {
  const viewer = useViewer();
  const titleId = useId();
  const [picked, setPicked] = useState<MemberCard[]>([]);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const isGroup = picked.length > 1;

  async function create() {
    setBusy(true);
    const id = isGroup
      ? await mockCreateGroup(viewer, title.trim(), picked)
      : await mockOpenDirect(viewer, picked[0]);
    setBusy(false);
    setPicked([]);
    setTitle("");
    onCreated(id);
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        onOpenChange(v);
        if (!v) {
          setPicked([]);
          setTitle("");
        }
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Nouvelle conversation</DialogTitle>
          <DialogDescription>
            Une personne pour un message direct, plusieurs pour un groupe.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <MemberSearch
            exclude={[viewer.id, ...picked.map((p) => p.id)]}
            onPick={(m) => setPicked((cur) => [...cur, m])}
          />
          {picked.length > 0 && (
            <ul className="flex flex-wrap gap-1.5">
              {picked.map((m) => (
                <li
                  key={m.id}
                  className="flex items-center gap-1 rounded-full border bg-muted/40 py-0.5 pr-1 pl-2 text-sm"
                >
                  {fullName(m)}
                  <button
                    type="button"
                    aria-label={`Retirer ${fullName(m)}`}
                    className="rounded-full p-0.5 hover:bg-muted"
                    onClick={() =>
                      setPicked((cur) => cur.filter((x) => x.id !== m.id))
                    }
                  >
                    <X className="size-3" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {isGroup && (
            <div className="grid gap-1.5">
              <Label htmlFor={titleId}>Nom du groupe</Label>
              <Input
                id={titleId}
                value={title}
                maxLength={100}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
          )}
        </div>
        <DialogFooter>
          <Button
            onClick={create}
            disabled={picked.length === 0 || (isGroup && !title.trim()) || busy}
          >
            {isGroup ? "Créer le groupe" : "Écrire"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Group settings: the owner renames, adds and removes; anyone can leave. */
export function GroupSettingsSheet({
  conversation,
  open,
  onOpenChange,
  onChanged,
  onLeft,
}: {
  conversation: ConversationOut;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChanged: () => void;
  onLeft: () => void;
}) {
  const viewer = useViewer();
  const titleId = useId();
  const owner = conversation.my_role === "owner";
  const [title, setTitle] = useState(conversation.title ?? "");
  const [busy, setBusy] = useState(false);

  async function apply(change: Parameters<typeof mockUpdateGroup>[1]) {
    setBusy(true);
    await mockUpdateGroup(conversation.id, change);
    setBusy(false);
    onChanged();
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-md">
        <SheetHeader>
          <SheetTitle>Réglages du groupe</SheetTitle>
          <SheetDescription>
            {owner
              ? "Vous êtes propriétaire du groupe."
              : "Seul le propriétaire peut renommer le groupe et gérer ses membres."}
          </SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-5 px-4 pb-4">
          <div className="grid gap-1.5">
            <Label htmlFor={titleId}>Nom</Label>
            <div className="flex gap-2">
              <Input
                id={titleId}
                value={title}
                maxLength={100}
                disabled={!owner || busy}
                onChange={(e) => setTitle(e.target.value)}
              />
              {owner && (
                <Button
                  variant="outline"
                  disabled={
                    !title.trim() || title === conversation.title || busy
                  }
                  onClick={() => apply({ title: title.trim() })}
                >
                  Renommer
                </Button>
              )}
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <h3 className="text-sm font-medium">
              Membres ({conversation.members.length})
            </h3>
            {owner && (
              <MemberSearch
                placeholder="Ajouter un membre…"
                exclude={conversation.members.map((m) => m.id)}
                disabled={busy}
                onPick={(m) => apply({ add: m })}
              />
            )}
            <ul className="flex flex-col gap-1">
              {conversation.members.map((m) => (
                <li
                  key={m.id}
                  className="flex items-center gap-2 rounded-md px-1 py-1 text-sm"
                >
                  <Avatar className="size-7">
                    <AvatarFallback className="text-[10px]">
                      {initialsOf(m.firstname, m.name)}
                    </AvatarFallback>
                  </Avatar>
                  <span className="flex-1 truncate">
                    {fullName(m)}
                    {m.id === viewer.id && (
                      <span className="text-muted-foreground"> (vous)</span>
                    )}
                  </span>
                  {owner && m.id !== viewer.id && (
                    <Button
                      variant="ghost"
                      size="icon"
                      className="size-7"
                      aria-label={`Retirer ${fullName(m)}`}
                      disabled={busy}
                      onClick={() => apply({ remove: m.id })}
                    >
                      <UserMinus className="size-3.5" />
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </div>

          <Button
            variant="outline"
            className="text-destructive hover:text-destructive"
            disabled={busy}
            onClick={async () => {
              if (
                !window.confirm(
                  owner
                    ? "Quitter le groupe ? Le membre le plus ancien en deviendra propriétaire."
                    : "Quitter le groupe ? Vous n’aurez plus accès à son historique."
                )
              )
                return;
              await mockUpdateGroup(conversation.id, { leave: viewer.id });
              onLeft();
            }}
          >
            <LogOut />
            Quitter le groupe
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
