"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { useId, useState, useTransition } from "react";

import { Switch } from "@/components/ui/switch";
import { setNewsletterSubscription } from "@/lib/actions/newsletter";
import type { NewsletterSubscription } from "@/lib/types";

/** The member's own newsletter consent, in the profile (#265). */
export function NewsletterToggle({
  initial,
}: {
  initial: NewsletterSubscription;
}) {
  const id = useId();
  const [sub, setSub] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function onChange(subscribed: boolean) {
    startTransition(async () => {
      const res = await setNewsletterSubscription(subscribed);
      if (!res.ok) return setError(res.error);
      setError(null);
      setSub(res.data);
    });
  }

  return (
    <section className="flex flex-col gap-2 border-t border-border pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Newsletter</h2>
      </div>
      <div className="flex items-start gap-3">
        <Switch
          id={id}
          checked={sub.subscribed}
          onCheckedChange={onChange}
          disabled={pending}
          className="mt-0.5"
        />
        <label htmlFor={id} className="text-sm leading-snug">
          {sub.wording.text}
        </label>
      </div>
      {sub.subscribed && sub.since && (
        <p className="text-xs text-muted-foreground">
          Abonné depuis le{" "}
          {format(new Date(sub.since), "d MMMM yyyy", { locale: fr })}.
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        La newsletter n’est envoyée qu’aux membres à jour de cotisation.
      </p>
    </section>
  );
}
