"use client";

import { Check, Download } from "lucide-react";
import { useState, useTransition } from "react";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { useRegistrants } from "@/hooks/use-registrants";
import { checkInUser, undoCheckIn } from "@/lib/actions";
import { fullName, initialsOf } from "@/lib/roles";
import type { EventOut } from "@/lib/types";

/**
 * Check-in of the registrants by the event's organisers
 * (POST/DELETE /event/{id}/checkin/{user_id}), and the sheet as CSV.
 */
export function EventAttendanceSheet({
  open,
  onOpenChange,
  event,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  event: EventOut;
}) {
  const {
    registrants,
    error: loadError,
    reload,
  } = useRegistrants(event.id, open);
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const present = registrants?.filter((r) => r.checked_in).length ?? 0;

  function toggle(userId: number, checkedIn: boolean) {
    setError(null);
    startTransition(async () => {
      const res = checkedIn
        ? await undoCheckIn(event.id, userId)
        : await checkInUser(event.id, userId);
      if (!res.ok) setError(res.error);
      await reload();
    });
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="overflow-y-auto">
        <SheetHeader>
          <SheetTitle>Présences</SheetTitle>
          <SheetDescription>
            {event.title} — {registrants ? present : event.attended_count}/
            {event.registered_count} présents
          </SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-2 px-4 pb-4">
          <Button asChild variant="outline" size="sm" className="self-start">
            <a href={`/api/event/${event.id}/registrants.csv`} download>
              <Download />
              Exporter en CSV
            </a>
          </Button>
          {(error ?? loadError) && (
            <p className="text-sm text-destructive">{error ?? loadError}</p>
          )}
          {registrants === null && !loadError && (
            <p className="text-sm text-muted-foreground">Chargement…</p>
          )}
          {registrants?.length === 0 && (
            <p className="text-sm text-muted-foreground">Aucun inscrit.</p>
          )}
          {registrants?.map((r) => (
            <div
              key={r.id}
              className="flex items-center gap-3 rounded-md border border-border p-3 text-sm"
            >
              <Avatar className="size-8">
                <AvatarFallback className="bg-primary text-xs font-semibold text-primary-foreground">
                  {initialsOf(r.firstname, r.name)}
                </AvatarFallback>
              </Avatar>
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="truncate font-medium">{fullName(r)}</span>
                <span className="truncate text-xs text-muted-foreground">
                  @{r.username}
                </span>
              </div>
              <Button
                size="sm"
                variant={r.checked_in ? "default" : "outline"}
                disabled={pending}
                onClick={() => toggle(r.id, r.checked_in)}
              >
                {r.checked_in && <Check />}
                {r.checked_in ? "Présent" : "Pointer"}
              </Button>
            </div>
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}
