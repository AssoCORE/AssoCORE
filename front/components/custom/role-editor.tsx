"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { History, ShieldAlert } from "lucide-react";
import { useState, useTransition } from "react";

import { NotWired } from "@/components/custom/not-wired";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { mockSetRoles } from "@/lib/mock/roles";
import {
  labelOf,
  ROLE_ADMIN,
  ROLE_MEMBER,
  ROLE_NAMES,
  roleDescription,
  roleToneClass,
} from "@/lib/roles";
import type { RoleChangeOut } from "@/lib/types";
import { cn } from "@/lib/utils";

export function RoleEditor({
  userName,
  initialRoles,
  isSelf,
  initialHistory,
}: {
  userName: string;
  initialRoles: string[];
  isSelf: boolean;
  initialHistory: RoleChangeOut[];
}) {
  const [saved, setSaved] = useState(() => new Set(initialRoles));
  const [draft, setDraft] = useState(() => new Set(initialRoles));
  const [history, setHistory] = useState(initialHistory);
  const [confirmAdmin, setConfirmAdmin] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [pending, startTransition] = useTransition();

  const granted = [...draft].filter((r) => !saved.has(r));
  const revoked = [...saved].filter((r) => !draft.has(r));
  const dirty = granted.length + revoked.length > 0;

  function toggle(role: string, on: boolean) {
    setMessage(null);
    setDraft((prev) => {
      const next = new Set(prev);
      if (on) next.add(role);
      else next.delete(role);
      return next;
    });
  }

  function onSave() {
    if (granted.includes(ROLE_ADMIN)) setConfirmAdmin(true);
    else save();
  }

  function save() {
    setConfirmAdmin(false);
    startTransition(async () => {
      const res = await mockSetRoles([...draft], {
        removesOwnAdmin: isSelf && revoked.includes(ROLE_ADMIN),
      });
      if (!res.ok) {
        setMessage({ ok: false, text: res.error });
        return;
      }
      const now = new Date().toISOString();
      setHistory((h) => [
        ...[...granted, ...revoked].map((role, i) => ({
          id: -Date.now() - i,
          role,
          action: granted.includes(role)
            ? ("grant" as const)
            : ("revoke" as const),
          changed_by: { id: 0, firstname: "Vous", name: "" },
          created_at: now,
        })),
        ...h,
      ]);
      setSaved(new Set(draft));
      setMessage({ ok: true, text: "Rôles mis à jour." });
    });
  }

  return (
    <section className="flex flex-col gap-4 border-t border-border pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Rôles</h2>
        <NotWired issue={178} />
      </div>

      <ul className="grid gap-3 sm:grid-cols-2">
        {ROLE_NAMES.map((role) => {
          const locked = role === ROLE_MEMBER;
          const id = `role-${role}`;
          return (
            <li key={role} className="flex items-start gap-3">
              <Checkbox
                id={id}
                checked={draft.has(role)}
                disabled={locked || pending}
                onCheckedChange={(v) => toggle(role, v === true)}
                className="mt-0.5"
              />
              <div className="flex flex-col gap-0.5">
                <Label
                  htmlFor={id}
                  className={cn(
                    "font-medium underline decoration-2 underline-offset-4",
                    roleToneClass[role]
                  )}
                >
                  {labelOf(role)}
                </Label>
                <p className="text-xs text-muted-foreground">
                  {roleDescription[role]}
                </p>
                {role === ROLE_ADMIN && isSelf && !draft.has(ROLE_ADMIN) && (
                  <p className="flex items-center gap-1 text-xs text-destructive">
                    <ShieldAlert className="size-3" />
                    Refusé si vous êtes le dernier admin.
                  </p>
                )}
              </div>
            </li>
          );
        })}
      </ul>

      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" onClick={onSave} disabled={!dirty || pending}>
          {pending ? "Enregistrement…" : "Enregistrer les rôles"}
        </Button>
        {dirty && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setDraft(new Set(saved))}
            disabled={pending}
          >
            Annuler
          </Button>
        )}
        {message && (
          <output
            className={cn(
              "text-sm",
              message.ok ? "text-primary" : "text-destructive"
            )}
          >
            {message.text}
          </output>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <h3 className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
          <History className="size-3.5" />
          Historique des rôles
        </h3>
        {history.length === 0 ? (
          <p className="text-xs text-muted-foreground">Aucun changement.</p>
        ) : (
          <ol className="flex flex-col gap-1.5 text-xs">
            {history.map((h) => (
              <li key={h.id} className="flex flex-wrap gap-x-1.5">
                <span className="text-muted-foreground">
                  {format(new Date(h.created_at), "d MMM yyyy, HH:mm", {
                    locale: fr,
                  })}
                </span>
                <span>
                  {h.action === "grant" ? "Ajout" : "Retrait"} du rôle{" "}
                  <strong className={roleToneClass[h.role]}>
                    {labelOf(h.role)}
                  </strong>
                </span>
                <span className="text-muted-foreground">
                  {h.changed_by
                    ? `par ${`${h.changed_by.firstname} ${h.changed_by.name}`.trim()}`
                    : "(automatique)"}
                </span>
              </li>
            ))}
          </ol>
        )}
      </div>

      <AlertDialog open={confirmAdmin} onOpenChange={setConfirmAdmin}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Nommer {userName} admin ?</AlertDialogTitle>
            <AlertDialogDescription>
              Un admin peut gérer tous les comptes, attribuer tous les rôles et
              supprimer des données. Ne donnez ce rôle qu’à une personne de
              confiance.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction onClick={save}>Nommer admin</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
