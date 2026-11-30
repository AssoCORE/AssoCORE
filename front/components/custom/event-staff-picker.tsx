"use client";

import { X } from "lucide-react";
import { useState, useTransition } from "react";

import { MemberSearch } from "@/components/custom/member-search";
import { NotWired } from "@/components/custom/not-wired";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { mockMember } from "@/lib/mock/directory";
import { fullName, initialsOf } from "@/lib/roles";
import type { MemberCard } from "@/lib/types";

/**
 * Event staff, for organisers. #208 adds `POST|DELETE /event/{id}/staff/{user_id}`
 * and `EventOut.staff: MemberCard[]`; until then names come from the mock
 * directory and changes stay in this view.
 */
export function EventStaffPicker({ staffIds }: { staffIds: number[] }) {
  const [staff, setStaff] = useState<MemberCard[]>(() =>
    staffIds.map(mockMember)
  );
  const [pending, startTransition] = useTransition();

  function change(next: MemberCard[]) {
    startTransition(async () => {
      await new Promise((r) => setTimeout(r, 250));
      setStaff(next);
    });
  }

  return (
    <section className="flex flex-col gap-2 border-t border-border pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Équipe</h2>
        <NotWired issue={208} />
      </div>
      <p className="text-xs text-muted-foreground">
        Les membres de l’équipe font l’appel et sont les contacts de
        l’évènement. Chacun est prévenu par une notification.
      </p>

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
              {fullName(m)}
              <Button
                variant="ghost"
                size="icon"
                className="size-6 rounded-full"
                aria-label={`Retirer ${fullName(m)} de l’équipe`}
                disabled={pending}
                onClick={() => change(staff.filter((s) => s.id !== m.id))}
              >
                <X className="size-3.5" />
              </Button>
            </li>
          ))}
        </ul>
      )}

      <MemberSearch
        placeholder="Ajouter à l’équipe…"
        exclude={staff.map((s) => s.id)}
        disabled={pending}
        onPick={(m) => change([...staff, m])}
      />
    </section>
  );
}
