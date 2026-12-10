"use client";

import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { updateSettings } from "@/lib/actions/settings";
import { labelOf, roleToneClass } from "@/lib/roles";

/** The settings hold MB; the page shows GB. */
const GB = 1024;

/**
 * Personal space per role (`nc_quota_<role>_mb`, #250 / #258). A user gets the
 * largest quota among their roles; lowering one never deletes files, it only
 * blocks new uploads above it.
 */
export function QuotaSettings({
  initial,
}: {
  /** MB per role name. */
  initial: Record<string, number>;
}) {
  const [saved, setSaved] = useState(initial);
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      Object.entries(initial).map(([r, b]) => [r, String(b / GB)])
    )
  );
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [pending, startTransition] = useTransition();

  const invalid = Object.values(draft).some((v) => !/^\d+(\.\d+)?$/.test(v));
  const changed = Object.keys(saved).filter(
    (r) => Number(draft[r]) * GB !== saved[r]
  );
  const lowered = changed.filter((r) => Number(draft[r]) * GB < saved[r]);

  function onSave() {
    startTransition(async () => {
      const res = await updateSettings(
        Object.fromEntries(
          changed.map((r) => [
            `nc_quota_${r}_mb`,
            Math.round(Number(draft[r]) * GB),
          ])
        )
      );
      if (!res.ok) return setMessage({ ok: false, text: res.error });
      setSaved(
        Object.fromEntries(
          Object.entries(draft).map(([r, v]) => [r, Math.round(Number(v) * GB)])
        )
      );
      setMessage({
        ok: true,
        text: "Quotas enregistrés : ils s’appliquent à chacun dans les minutes qui suivent.",
      });
    });
  }

  return (
    <div className="flex flex-col gap-3 rounded-lg border p-3">
      <h3 className="text-sm font-medium">Espace personnel par rôle</h3>
      <ul className="grid gap-2 sm:grid-cols-2">
        {Object.keys(saved).map((role) => (
          <li key={role} className="flex items-center gap-2">
            <label
              htmlFor={`quota-${role}`}
              className={`flex-1 text-sm ${roleToneClass[role] ?? ""}`}
            >
              {labelOf(role)}
            </label>
            <Input
              id={`quota-${role}`}
              inputMode="decimal"
              value={draft[role]}
              onChange={(e) =>
                setDraft((d) => ({ ...d, [role]: e.target.value }))
              }
              className="w-20 text-right"
              disabled={pending}
            />
            <span className="w-6 text-sm text-muted-foreground">Go</span>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        0 = pas d’espace personnel : le membre ne voit que les dossiers
        partagés. Chacun reçoit le plus grand quota parmi ses rôles.
      </p>
      {lowered.length > 0 && (
        <p className="text-xs text-amber-700 dark:text-amber-300">
          Baisser un quota ne supprime aucun fichier : les membres au-dessus ne
          pourront simplement plus rien déposer.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          size="sm"
          onClick={onSave}
          disabled={changed.length === 0 || invalid || pending}
        >
          {pending ? "Enregistrement…" : "Enregistrer les quotas"}
        </Button>
        {message && (
          <output
            className={
              message.ok ? "text-xs text-primary" : "text-xs text-destructive"
            }
          >
            {message.text}
          </output>
        )}
      </div>
    </div>
  );
}
