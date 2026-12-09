"use client";

import { LogOut, UserMinus, X } from "lucide-react";
import { useEffect, useId, useState } from "react";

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
  addMember,
  createGroup,
  leaveConversation,
  listMembers,
  openDirect,
  removeMember,
  renameGroup,
} from "@/lib/actions/messages";
import type { ActionResult } from "@/lib/api";
import { fullName, initialsOf } from "@/lib/roles";
import type {
  ConversationMemberOut,
  ConversationOut,
  MemberCard,
} from "@/lib/types";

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
  const viewer = useAuth();
  const titleId = useId();
  const [picked, setPicked] = useState<MemberCard[]>([]);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isGroup = picked.length > 1;

  async function create() {
    setBusy(true);
    setError(null);
    const res = isGroup
      ? await createGroup(
          title.trim(),
          picked.map((p) => p.id)
        )
      : await openDirect(picked[0].id);
    setBusy(false);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setPicked([]);
    setTitle("");
    onCreated(res.data.id);
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        onOpenChange(v);
        if (!v) {
          setPicked([]);
          setTitle("");
          setError(null);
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
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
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
  const viewer = useAuth();
  const titleId = useId();
  const owner = conversation.my_role === "owner";
  const [title, setTitle] = useState(conversation.title ?? "");
  const [members, setMembers] = useState<ConversationMemberOut[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    if (!open) return;
    let live = true;
    listMembers(conversation.id).then((res) => {
      if (!live) return;
      if (res.ok) setMembers(res.data);
      else setError(res.error);
    });
    return () => {
      live = false;
    };
  }, [open, conversation.id, version]);

  async function apply(call: () => Promise<ActionResult<unknown>>) {
    setBusy(true);
    setError(null);
    const res = await call();
    setBusy(false);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setVersion((v) => v + 1);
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
                  onClick={() =>
                    apply(() => renameGroup(conversation.id, title.trim()))
                  }
                >
                  Renommer
                </Button>
              )}
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <h3 className="text-sm font-medium">
              Membres ({members?.length ?? conversation.members_count})
            </h3>
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            {owner && (
              <MemberSearch
                placeholder="Ajouter un membre…"
                exclude={(members ?? []).map((m) => m.id)}
                disabled={busy || members === null}
                onPick={(m) => apply(() => addMember(conversation.id, m.id))}
              />
            )}
            <ul className="flex flex-col gap-1">
              {(members ?? []).map((m) => (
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
                    {m.role === "owner" && (
                      <span className="text-muted-foreground">
                        {" "}
                        · propriétaire
                      </span>
                    )}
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
                      onClick={() =>
                        apply(() => removeMember(conversation.id, m.id))
                      }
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
              setBusy(true);
              const res = await leaveConversation(conversation.id);
              setBusy(false);
              if (res.ok) onLeft();
              else setError(res.error);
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
