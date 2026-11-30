"use client";

import { formatDistanceToNow } from "date-fns";
import { fr } from "date-fns/locale";
import { Ban, MailPlus, RefreshCw } from "lucide-react";
import { useMemo, useState, useTransition } from "react";
import { z } from "zod";

import { NotWired } from "@/components/custom/not-wired";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  BULK_INVITE_MAX,
  INVITE_EXPIRE_DAYS,
  mockInvite,
  mockResend,
  mockRevoke,
} from "@/lib/mock/invitations";
import {
  labelOf,
  ROLE_ADMIN,
  ROLE_COMMUNICATION,
  ROLE_STAFF,
  ROLE_TREASURER,
  roleToneClass,
} from "@/lib/roles";
import type { InvitationOut, InvitationStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const extraRoles = [ROLE_STAFF, ROLE_TREASURER, ROLE_COMMUNICATION, ROLE_ADMIN];

const statusLabel: Record<InvitationStatus, string> = {
  pending: "En attente",
  expired: "Expirée",
  accepted: "Acceptée",
  revoked: "Révoquée",
};

const statusClass: Record<InvitationStatus, string> = {
  pending: "bg-primary/10 text-primary",
  expired: "bg-amber-500/10 text-amber-700 dark:text-amber-300",
  accepted: "bg-muted text-muted-foreground",
  revoked: "bg-destructive/10 text-destructive",
};

const emailSchema = z.email();

/** Splits a pasted list on commas, semicolons, spaces and line breaks. */
function parseEmails(raw: string) {
  const all = [
    ...new Set(
      raw
        .split(/[\s,;]+/)
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean)
    ),
  ];
  return {
    valid: all.filter((e) => emailSchema.safeParse(e).success),
    invalid: all.filter((e) => !emailSchema.safeParse(e).success),
  };
}

export function InvitationsPanel({
  initial,
  canGrantRoles,
}: {
  initial: InvitationOut[];
  /** Only admins may invite with roles beyond `member`. */
  canGrantRoles: boolean;
}) {
  const [invitations, setInvitations] = useState(initial);
  const [filter, setFilter] = useState<InvitationStatus | "all">("pending");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [, startTransition] = useTransition();

  const shown =
    filter === "all"
      ? invitations
      : invitations.filter((i) => i.status === filter);

  function replace(updated: InvitationOut) {
    setInvitations((list) =>
      list.map((i) => (i.id === updated.id ? updated : i))
    );
  }

  function act(inv: InvitationOut, fn: typeof mockResend) {
    setBusyId(inv.id);
    startTransition(async () => {
      replace(await fn(inv));
      setBusyId(null);
    });
  }

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 p-4 md:p-6">
        <header className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold">Invitations</h2>
          <NotWired issue={187} />
          <div className="ml-auto">
            <InviteDialog
              canGrantRoles={canGrantRoles}
              onInvited={(created) =>
                setInvitations((list) => [...created, ...list])
              }
            />
          </div>
        </header>

        <div className="flex flex-wrap gap-1" role="tablist">
          {(["pending", "expired", "accepted", "revoked", "all"] as const).map(
            (s) => (
              <Button
                key={s}
                role="tab"
                aria-selected={filter === s}
                size="sm"
                variant={filter === s ? "secondary" : "ghost"}
                onClick={() => setFilter(s)}
              >
                {s === "all" ? "Toutes" : statusLabel[s]}
                <span className="text-xs text-muted-foreground">
                  {s === "all"
                    ? invitations.length
                    : invitations.filter((i) => i.status === s).length}
                </span>
              </Button>
            )
          )}
        </div>

        {shown.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            Aucune invitation.
          </p>
        ) : (
          <ul className="divide-y">
            {shown.map((inv) => (
              <li
                key={inv.id}
                className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:gap-4"
              >
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate text-sm font-medium">
                    {inv.email}
                  </span>
                  <span className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
                    {inv.roles.map((r) => (
                      <span key={r} className={roleToneClass[r]}>
                        {labelOf(r)}
                      </span>
                    ))}
                    <span>
                      {inv.invited_by
                        ? `par ${inv.invited_by.firstname}`
                        : "inviteur supprimé"}
                    </span>
                    {inv.status === "pending" && (
                      <span>
                        expire{" "}
                        {formatDistanceToNow(new Date(inv.expires_at), {
                          addSuffix: true,
                          locale: fr,
                        })}
                      </span>
                    )}
                  </span>
                </div>
                <span
                  className={cn(
                    "w-fit rounded-full px-2 py-0.5 text-xs font-medium",
                    statusClass[inv.status]
                  )}
                >
                  {statusLabel[inv.status]}
                </span>
                {(inv.status === "pending" || inv.status === "expired") && (
                  <div className="flex gap-1">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busyId === inv.id}
                      onClick={() => act(inv, mockResend)}
                    >
                      <RefreshCw />
                      Renvoyer
                    </Button>
                    {inv.status === "pending" && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-destructive hover:text-destructive"
                        disabled={busyId === inv.id}
                        onClick={() => act(inv, mockRevoke)}
                      >
                        <Ban />
                        Révoquer
                      </Button>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function InviteDialog({
  canGrantRoles,
  onInvited,
}: {
  canGrantRoles: boolean;
  onInvited: (created: InvitationOut[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [raw, setRaw] = useState("");
  const [roles, setRoles] = useState<string[]>([]);
  const [result, setResult] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const { valid, invalid } = useMemo(() => parseEmails(raw), [raw]);
  const tooMany = valid.length > BULK_INVITE_MAX;

  function reset() {
    setRaw("");
    setRoles([]);
    setResult(null);
  }

  function onSubmit() {
    startTransition(async () => {
      const { created, conflicts } = await mockInvite(valid, roles);
      onInvited(created);
      if (conflicts.length === 0) {
        setOpen(false);
        reset();
        return;
      }
      setRaw(conflicts.join("\n"));
      setResult(
        `${created.length} invitation(s) envoyée(s). Ces adresses ont déjà un compte : ${conflicts.join(", ")}`
      );
    });
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        setOpen(v);
        if (!v) reset();
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm">
          <MailPlus />
          Inviter
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Inviter des membres</DialogTitle>
          <DialogDescription>
            Une adresse, ou une liste collée (jusqu’à {BULK_INVITE_MAX}). Chaque
            personne reçoit un lien valable {INVITE_EXPIRE_DAYS} jours.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor="invite-emails">Adresses email</Label>
            <Textarea
              id="invite-emails"
              rows={5}
              placeholder={"prenom.nom@example.org\nautre@example.org"}
              value={raw}
              onChange={(e) => setRaw(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              {valid.length} adresse{valid.length > 1 ? "s" : ""} valide
              {valid.length > 1 ? "s" : ""}
              {invalid.length > 0 && (
                <span className="text-destructive">
                  {" "}
                  · ignorées : {invalid.join(", ")}
                </span>
              )}
            </p>
            {tooMany && (
              <p className="text-xs text-destructive">
                {BULK_INVITE_MAX} adresses maximum par envoi.
              </p>
            )}
          </div>

          {canGrantRoles && (
            <fieldset className="grid gap-2">
              <legend className="mb-1 text-sm font-medium">
                Rôles en plus de Membre
              </legend>
              <div className="flex flex-wrap gap-4">
                {extraRoles.map((r) => (
                  <Label key={r} className="flex items-center gap-2">
                    <Checkbox
                      checked={roles.includes(r)}
                      onCheckedChange={(v) =>
                        setRoles((cur) =>
                          v === true ? [...cur, r] : cur.filter((x) => x !== r)
                        )
                      }
                    />
                    <span className={roleToneClass[r]}>{labelOf(r)}</span>
                  </Label>
                ))}
              </div>
            </fieldset>
          )}

          {result && <p className="text-sm text-amber-700">{result}</p>}
        </div>

        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => setOpen(false)}
            disabled={pending}
          >
            Annuler
          </Button>
          <Button
            onClick={onSubmit}
            disabled={valid.length === 0 || tooMany || pending}
          >
            {pending
              ? "Envoi…"
              : valid.length > 1
                ? `Envoyer ${valid.length} invitations`
                : "Envoyer l’invitation"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
