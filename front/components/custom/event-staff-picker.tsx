"use client";

import { X } from "lucide-react";
import { useState, useTransition } from "react";

import { MemberSearch } from "@/components/custom/member-search";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { addEventStaff, removeEventStaff } from "@/lib/actions";
import { fullName, initialsOf } from "@/lib/roles";
import type { EventOut, MemberCard } from "@/lib/types";

/**
 * An event's staff: its contacts for every member, editable by the creator, the
 * `staff` role and admins (POST|DELETE /event/{id}/staff/{user_id}).
 */
export function EventStaffPicker({
  event,
  editable,
}: {
  event: EventOut;
  editable: boolean;
}) {
  const [staff, setStaff] = useState<MemberCard[]>(event.staff);
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function change(call: () => ReturnType<typeof addEventStaff>) {
    setError(null);
    startTransition(async () => {
      const res = await call();
      if (res.ok) setStaff(res.data.staff);
      else setError(res.error);
    });
  }

  if (!editable && staff.length === 0) return null;

  return (
    <section className="flex flex-col gap-2 border-t border-border pt-4">
      <h2 className="text-sm font-semibold">Équipe</h2>
      {editable && (
        <p className="text-xs text-muted-foreground">
          Les membres de l’équipe font l’appel et sont les contacts de
          l’évènement. Chacun est prévenu par une notification.
        </p>
      )}

      {staff.length === 0 ? (
        <p className="text-sm text-muted-foreground">Aucun membre d’équipe.</p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {staff.map((m) => (
            <li
              key={m.id}
              className="flex items-center gap-2 rounded-full border bg-muted/40 py-1 pr-1 pl-1 text-sm"
            >
              <Avatar className="size-6">
                <AvatarFallback className="text-[10px]">
                  {initialsOf(m.firstname, m.name)}
                </AvatarFallback>
              </Avatar>
              <span className={editable ? undefined : "pr-2"}>
                {fullName(m)}
              </span>
              {editable && (
                <Button
                  variant="ghost"
                  size="icon"
                  className="size-6 rounded-full"
                  aria-label={`Retirer ${fullName(m)} de l’équipe`}
                  disabled={pending}
                  onClick={() => change(() => removeEventStaff(event.id, m.id))}
                >
                  <X className="size-3.5" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      {editable && (
        <MemberSearch
          placeholder="Ajouter à l’équipe…"
          exclude={staff.map((s) => s.id)}
          disabled={pending}
          onPick={(m) => change(() => addEventStaff(event.id, m.id))}
        />
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </section>
  );
}
