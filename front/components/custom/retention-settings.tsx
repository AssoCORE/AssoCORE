"use client";

import { RotateCcw, Scale } from "lucide-react";
import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { updateSettings } from "@/lib/actions/settings";
import { formatDuration } from "@/lib/format";
import type { RetentionRule } from "@/lib/types";
import { cn } from "@/lib/utils";

const unitShort = { days: "jours", months: "mois", years: "ans" } as const;

/** A section of /settings with one row per retention key. */
export function RetentionSettings({
  initialRules,
  title = "Données personnelles",
  description = "Durée de conservation de chaque donnée. Passé ce délai, elle est supprimée automatiquement chaque nuit. La politique de confidentialité affiche ces valeurs.",
  children,
}: {
  initialRules: RetentionRule[];
  title?: string;
  description?: string;
  /** Extra rows above the retention list (e.g. storage quotas). */
  children?: React.ReactNode;
}) {
  const [saved, setSaved] = useState(initialRules);
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries(initialRules.map((r) => [r.key, String(r.value)]))
  );
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [pending, startTransition] = useTransition();

  // The API refuses values outside [min, max]; check the same bounds here.
  function errorOf(rule: RetentionRule): string | null {
    const raw = draft[rule.key];
    if (!/^\d+$/.test(raw)) return "Nombre entier attendu";
    const v = Number(raw);
    if (v < rule.min)
      return rule.legalBasis
        ? `Minimum légal : ${formatDuration(rule.min, rule.unit)}`
        : `Minimum : ${formatDuration(rule.min, rule.unit)}`;
    if (v > rule.max) return `Maximum : ${formatDuration(rule.max, rule.unit)}`;
    return null;
  }

  const changed = saved.filter((r) => draft[r.key] !== String(r.value));
  const invalid = saved.some((r) => errorOf(r) !== null);

  function onSave() {
    setMessage(null);
    startTransition(async () => {
      const res = await updateSettings(
        Object.fromEntries(changed.map((r) => [r.key, Number(draft[r.key])]))
      );
      if (!res.ok) return setMessage({ ok: false, text: res.error });
      setSaved((rules) =>
        rules.map((r) => ({ ...r, value: Number(draft[r.key]) }))
      );
      setMessage({
        ok: true,
        text: `${changed.length} durée${changed.length > 1 ? "s" : ""} enregistrée${changed.length > 1 ? "s" : ""}, appliquée${changed.length > 1 ? "s" : ""} à la prochaine purge.`,
      });
    });
  }

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 p-6">
        <header className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold">{title}</h2>
          </div>
          <p className="text-sm text-muted-foreground">{description}</p>
        </header>

        {children}

        <ul className="divide-y rounded-lg border">
          {saved.map((rule) => {
            const error = errorOf(rule);
            const id = `retention-${rule.key}`;
            const isDefault = draft[rule.key] === String(rule.default);
            return (
              <li
                key={rule.key}
                className="grid gap-2 p-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-4"
              >
                <div className="flex min-w-0 flex-col gap-0.5">
                  <label htmlFor={id} className="text-sm font-medium">
                    {rule.data}
                  </label>
                  <p className="text-xs text-muted-foreground">
                    Compté {rule.from} · par défaut{" "}
                    {formatDuration(rule.default, rule.unit)} · de{" "}
                    {formatDuration(rule.min, rule.unit)} à{" "}
                    {formatDuration(rule.max, rule.unit)}
                  </p>
                  {rule.legalBasis && (
                    <p className="flex items-center gap-1 text-xs text-amber-700 dark:text-amber-300">
                      <Scale className="size-3" />
                      {rule.legalBasis}
                    </p>
                  )}
                  {error && (
                    <p role="alert" className="text-xs text-destructive">
                      {error}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Input
                    id={id}
                    inputMode="numeric"
                    value={draft[rule.key]}
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, [rule.key]: e.target.value }))
                    }
                    aria-invalid={error !== null}
                    className={cn(
                      "w-20 text-right",
                      error && "border-destructive"
                    )}
                    disabled={pending}
                  />
                  <span className="w-10 text-sm text-muted-foreground">
                    {unitShort[rule.unit]}
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    title="Revenir à la valeur par défaut"
                    aria-label={`Revenir à la valeur par défaut pour : ${rule.data}`}
                    disabled={isDefault || pending}
                    onClick={() =>
                      setDraft((d) => ({
                        ...d,
                        [rule.key]: String(rule.default),
                      }))
                    }
                  >
                    <RotateCcw />
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>

        <div className="flex flex-wrap items-center gap-3">
          <Button
            onClick={onSave}
            disabled={changed.length === 0 || invalid || pending}
          >
            {pending ? "Enregistrement…" : "Enregistrer"}
          </Button>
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
      </CardContent>
    </Card>
  );
}
