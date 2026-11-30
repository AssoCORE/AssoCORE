"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { useId, useState, useTransition } from "react";

import { NotWired } from "@/components/custom/not-wired";
import { Switch } from "@/components/ui/switch";
import { mockSetSubscription } from "@/lib/mock/newsletter";
import {
  NEWSLETTER_CONSENT_VERSION,
  NEWSLETTER_CONSENT_WORDING,
} from "@/lib/newsletter";
import type { NewsletterSubscription } from "@/lib/types";

/** The member's own newsletter consent, in the profile (#265). */
export function NewsletterToggle({
  initial,
}: {
  initial: NewsletterSubscription;
}) {
  const id = useId();
  const [sub, setSub] = useState(initial);
  const [pending, startTransition] = useTransition();

  function onChange(subscribed: boolean) {
    startTransition(async () => {
      setSub(await mockSetSubscription(subscribed, NEWSLETTER_CONSENT_VERSION));
    });
  }

  return (
    <section className="flex flex-col gap-2 border-t border-border pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Newsletter</h2>
        <NotWired issue={260} />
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
          {NEWSLETTER_CONSENT_WORDING[NEWSLETTER_CONSENT_VERSION]}
        </label>
      </div>
      {sub.changed_at && (
        <p className="text-xs text-muted-foreground">
          {sub.subscribed ? "Abonné" : "Désabonné"} depuis le{" "}
          {format(new Date(sub.changed_at), "d MMMM yyyy", { locale: fr })}.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        La newsletter n’est envoyée qu’aux membres à jour de cotisation.
      </p>
    </section>
  );
}
