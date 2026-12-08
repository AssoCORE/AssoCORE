"use client";

import {
  Calendar,
  ChevronLeft,
  ClipboardCheck,
  Download,
  MessagesSquare,
  Ticket,
  Users,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/AuthProvider";
import { EventManageMenu } from "@/components/custom/event-manage-menu";
import { EventStaffPicker } from "@/components/custom/event-staff-picker";
import { EventTickets } from "@/components/custom/event-tickets";
import { TicketButton } from "@/components/custom/ticket-button";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { eventStatus, useEventActions } from "@/hooks/use-event-actions";
import { useRegistrants } from "@/hooks/use-registrants";
import { formatCents } from "@/lib/finance";
import { formatEventRange } from "@/lib/format";
import { mockPriceOf } from "@/lib/mock/tickets";
import { FINANCE_ROLES, fullName, hasRole, initialsOf } from "@/lib/roles";
import type { EventOut } from "@/lib/types";
import { cn } from "@/lib/utils";

export function EventDetail({ event }: { event: EventOut }) {
  const router = useRouter();
  const actions = useEventActions(event, {
    onDeleted: () => router.push("/event"),
  });
  const { registered, past, pending, error, organiser } = actions;
  const status = eventStatus(event, registered);
  const me = useAuth();
  // Mock until #302 adds the price to EventOut.
  const price = mockPriceOf(event.id);

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <Button asChild variant="ghost" size="sm" className="self-start">
        <Link href="/event">
          <ChevronLeft />
          Tous les évènements
        </Link>
      </Button>

      <Card className="overflow-hidden p-0">
        <div
          className={cn(
            "h-32 w-full",
            registered
              ? "bg-gradient-to-r from-emerald-200 to-emerald-400"
              : "bg-gradient-to-r from-sky-200 to-sky-400"
          )}
          aria-hidden
        />
      </Card>

      <div className="grid flex-1 min-h-0 grid-cols-[minmax(0,1fr)] gap-4 md:gap-6 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Card className="h-full">
          <CardContent className="flex h-full flex-col gap-5 p-6">
            <header className="flex items-start justify-between gap-3">
              <h1 className="text-xl font-semibold">{event.title}</h1>
              <div className="flex shrink-0 items-center gap-1">
                <Badge className={cn("whitespace-nowrap", status.className)}>
                  {status.label}
                </Badge>
                <EventManageMenu event={event} actions={actions} />
              </div>
            </header>

            <div className="grid gap-3 text-sm sm:grid-cols-2">
              <Info icon={Calendar} label="Date">
                {formatEventRange(event)}
              </Info>
              <Info icon={Users} label="Participants">
                {event.registered_count}/{event.registrations_limits}
              </Info>
              <Info icon={Ticket} label="Places restantes">
                {event.is_full ? "Complet" : event.spots_left}
              </Info>
              <Info icon={Ticket} label="Prix">
                {price ? formatCents(price) : "Gratuit"}
              </Info>
              {organiser && (
                <Info icon={ClipboardCheck} label="Présents">
                  {event.attended_count}/{event.registered_count}
                </Info>
              )}
            </div>

            <section className="flex flex-col gap-1 border-t border-border pt-4">
              <h2 className="text-sm font-semibold">Description</h2>
              <p className="whitespace-pre-line text-sm text-muted-foreground">
                {event.description || "Aucune description."}
              </p>
            </section>

            <EventStaffPicker event={event} editable={actions.canEdit} />
            {/* Ticket list: finance roles and the event's organisers. */}
            {price !== null &&
              (actions.canEdit || hasRole(me, ...FINANCE_ROLES)) && (
                <EventTickets eventId={event.id} />
              )}

            {/* The event chat holds registrants, event staff and admins (#237). */}
            {(registered || organiser) && (
              <Button
                asChild
                variant="outline"
                size="sm"
                className="self-start"
              >
                <Link href={`/messages?event=${event.id}`}>
                  <MessagesSquare />
                  Discussion
                </Link>
              </Button>
            )}

            {!past && price && !registered && (
              <TicketButton
                event={event}
                priceCents={price}
                className="self-start"
              />
            )}
            {!past && !(price && !registered) && (
              <Button
                variant={registered ? "outline" : "default"}
                className="self-start"
                disabled={pending || (!registered && event.is_full)}
                onClick={actions.toggleRegistration}
              >
                {registered
                  ? "Se désinscrire"
                  : event.is_full
                    ? "Complet"
                    : "S'inscrire"}
              </Button>
            )}
            {past && (
              <p className="text-sm text-muted-foreground">
                Cet évènement est terminé.
              </p>
            )}
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
          </CardContent>
        </Card>

        {organiser && <RegistrantsCard eventId={event.id} />}
      </div>
    </div>
  );
}

/** Organisers only: names come from GET /event/{id}/registrants, never from EventOut. */
function RegistrantsCard({ eventId }: { eventId: number }) {
  const { registrants, error } = useRegistrants(eventId, true);

  return (
    <Card className="h-full">
      <CardContent className="flex h-full flex-col gap-3 overflow-y-auto p-6">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">Inscrits</h2>
          <Button asChild variant="ghost" size="sm">
            <a href={`/api/event/${eventId}/registrants.csv`} download>
              <Download />
              CSV
            </a>
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        {registrants === null && !error && (
          <p className="text-sm text-muted-foreground">Chargement…</p>
        )}
        {registrants?.length === 0 && (
          <p className="text-sm text-muted-foreground">Aucun inscrit.</p>
        )}
        {registrants?.map((r) => (
          <div key={r.id} className="flex items-center gap-3 text-sm">
            <Avatar className="size-8">
              <AvatarFallback className="bg-primary text-xs font-semibold text-primary-foreground">
                {initialsOf(r.firstname, r.name)}
              </AvatarFallback>
            </Avatar>
            <span className="flex-1 truncate">{fullName(r)}</span>
            {r.checked_in && (
              <Badge className="bg-emerald-100 text-emerald-800 hover:bg-emerald-100">
                Présent
              </Badge>
            )}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function Info({
  icon: Icon,
  label,
  children,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-start gap-2">
      <Icon className="mt-0.5 size-4 shrink-0 text-primary" />
      <div className="flex flex-col">
        <span className="text-xs text-muted-foreground">{label}</span>
        <span className="font-medium">{children}</span>
      </div>
    </div>
  );
}
