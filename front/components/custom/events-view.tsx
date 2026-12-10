"use client";

import { format, isSameDay, startOfDay } from "date-fns";
import { fr } from "date-fns/locale";
import { BellRing, CalendarPlus, Plus, Trash2 } from "lucide-react";
import { useMemo, useState, useTransition } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { EventCard } from "@/components/custom/event-card";
import { EventFormSheet } from "@/components/custom/event-form-sheet";
import {
  type MarkedDay,
  MiniCalendar,
} from "@/components/custom/mini-calendar";
import { ReminderSheet } from "@/components/custom/reminder-sheet";
import { SearchBar } from "@/components/custom/search-bar";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
} from "@/components/ui/dropdown-menu";
import { useUrlParam, useUrlSearch } from "@/hooks/use-url-search";
import { deleteAllReminders, deleteReminder } from "@/lib/actions";
import { hasRole, ROLE_ADMIN, ROLE_STAFF } from "@/lib/roles";
import type { EventOut, ReminderOut } from "@/lib/types";

/** What the list shows when no day is selected. */
export type EventFilter = "upcoming" | "all" | "past" | "mine";

export const EVENT_FILTERS: Record<EventFilter, string> = {
  upcoming: "À venir",
  all: "Tout",
  past: "Passés",
  mine: "Mes inscriptions",
};

type Entry =
  | { kind: "event"; at: Date; event: EventOut }
  | { kind: "reminder"; at: Date; reminder: ReminderOut };

/**
 * /event: the calendar of events and of the user's own reminders, and the list
 * beside it, for the selected day or by filter. The calendar keeps every event
 * the search matches; the filter narrows the list only.
 */
export function EventsView({
  events,
  total,
  reminders,
  filter,
}: {
  events: EventOut[] | null;
  total: number;
  reminders: ReminderOut[] | null;
  filter: EventFilter;
}) {
  const user = useAuth();
  const search = useUrlSearch();
  const filterParam = useUrlParam("filter", "upcoming");
  const [selectedDay, setSelectedDay] = useState<Date | undefined>();
  const [creatingReminder, setCreatingReminder] = useState(false);
  const [creatingEvent, setCreatingEvent] = useState(false);
  // POST /event/ is staff/admin on the backend; this only hides the button.
  const canCreateEvent = hasRole(user, ROLE_ADMIN, ROLE_STAFF);
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  // Reminders are the user's own: searched here, the backend searches events.
  const q = search.value.trim().toLowerCase();
  const matchingReminders = useMemo(
    () =>
      (reminders ?? []).filter(
        (r) =>
          !q ||
          r.title.toLowerCase().includes(q) ||
          r.description?.toLowerCase().includes(q)
      ),
    [reminders, q]
  );

  const markedDays = useMemo<MarkedDay[]>(
    () => [
      ...(events ?? []).map((e) => ({
        date: new Date(e.start_date),
        end: new Date(e.end_date),
        tone: e.is_registered ? ("green" as const) : ("blue" as const),
      })),
      ...matchingReminders.map((r) => ({
        date: new Date(r.date),
        tone: "amber" as const,
      })),
    ],
    [events, matchingReminders]
  );

  const entries = useMemo(() => {
    const now = new Date();
    const today = startOfDay(now);
    const day = selectedDay && {
      start: startOfDay(selectedDay),
      end: new Date(startOfDay(selectedDay).getTime() + 86_400_000),
    };
    const list: Entry[] = [];
    for (const event of events ?? []) {
      const start = new Date(event.start_date);
      const end = new Date(event.end_date);
      if (filter === "mine" && !event.is_registered) continue;
      if (day) {
        if (start >= day.end || end < day.start) continue;
      } else if (filter === "upcoming" && end < now) continue;
      else if (filter === "past" && end >= now) continue;
      list.push({ kind: "event", at: start, event });
    }
    if (filter !== "mine") {
      for (const reminder of matchingReminders) {
        const at = new Date(reminder.date);
        if (day) {
          if (!isSameDay(at, day.start)) continue;
        } else if (filter === "upcoming" && at < today) continue;
        else if (filter === "past" && at >= today) continue;
        list.push({ kind: "reminder", at, reminder });
      }
    }
    // The past reads backwards from now, the rest forwards.
    const sign = !day && filter === "past" ? -1 : 1;
    return list.sort((a, b) => sign * (a.at.getTime() - b.at.getTime()));
  }, [events, matchingReminders, filter, selectedDay]);

  function onDeleteAll() {
    const count = reminders?.length ?? 0;
    if (!window.confirm(`Supprimer vos ${count} rappel(s), passés compris ?`))
      return;
    setError(null);
    startTransition(async () => {
      const res = await deleteAllReminders();
      if (!res.ok) setError(res.error);
    });
  }

  function onDelete(reminder: ReminderOut) {
    if (!window.confirm(`Supprimer le rappel « ${reminder.title} » ?`)) return;
    setError(null);
    startTransition(async () => {
      const res = await deleteReminder(reminder.id);
      if (!res.ok) setError(res.error);
    });
  }

  return (
    <div className="grid flex-1 min-h-0 auto-rows-fr gap-4 md:gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
      <Card className="h-full min-h-0">
        <CardContent className="flex h-full flex-col gap-4 p-6">
          <MiniCalendar
            markedDays={markedDays}
            selectedDay={selectedDay}
            onSelectDay={(day) =>
              setSelectedDay(
                selectedDay && isSameDay(day, selectedDay) ? undefined : day
              )
            }
          />
          <ul className="mt-auto flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <Legend className="bg-role-user">Évènement</Legend>
            <Legend className="bg-primary">Inscrit</Legend>
            <Legend className="bg-role-tresorier">Mon rappel</Legend>
          </ul>
        </CardContent>
      </Card>

      <div className="flex h-full min-h-0 flex-col gap-3">
        <SearchBar
          placeholder="Rechercher un évènement, un rappel…"
          value={search.value}
          onChange={search.setValue}
          filterActive={filter !== "upcoming"}
          filters={
            <>
              <DropdownMenuLabel>Afficher</DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuRadioGroup
                value={filter}
                onValueChange={filterParam.setValue}
              >
                {(Object.keys(EVENT_FILTERS) as EventFilter[]).map((key) => (
                  <DropdownMenuRadioItem key={key} value={key}>
                    {EVENT_FILTERS[key]}
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>
            </>
          }
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="truncate text-base font-semibold first-letter:uppercase">
            {selectedDay
              ? format(selectedDay, "EEEE d MMMM", { locale: fr })
              : EVENT_FILTERS[filter]}
          </h2>
          <div className="flex shrink-0 flex-wrap gap-2">
            {selectedDay && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setSelectedDay(undefined)}
              >
                Tout afficher
              </Button>
            )}
            {canCreateEvent && (
              <Button size="sm" onClick={() => setCreatingEvent(true)}>
                <CalendarPlus />
                Nouvel évènement
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={() => setCreatingReminder(true)}
            >
              <Plus />
              Nouveau rappel
            </Button>
          </div>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}

        <div className="flex flex-1 flex-col gap-3 overflow-y-auto pr-1">
          {events === null && (
            <p className="text-sm text-destructive">
              Impossible de charger les évènements.
            </p>
          )}
          {reminders === null && (
            <p className="text-sm text-destructive">
              Impossible de charger les rappels.
            </p>
          )}
          {entries.map((entry) =>
            entry.kind === "event" ? (
              <EventCard key={`e-${entry.event.id}`} event={entry.event} />
            ) : (
              <ReminderRow
                key={`r-${entry.reminder.id}`}
                reminder={entry.reminder}
                disabled={pending}
                onDelete={onDelete}
              />
            )
          )}
          {entries.length === 0 && (
            <p className="text-sm text-muted-foreground">Rien de prévu.</p>
          )}
          {events && total > events.length && (
            <p className="text-xs text-muted-foreground">
              {events.length} évènements affichés sur {total} : affinez la
              recherche.
            </p>
          )}
        </div>
        {!!reminders?.length && (
          <Button
            variant="ghost"
            size="sm"
            className="self-end text-brand-red hover:text-brand-red"
            onClick={onDeleteAll}
            disabled={pending}
          >
            <Trash2 />
            Supprimer tous mes rappels
          </Button>
        )}
      </div>

      <ReminderSheet
        open={creatingReminder}
        onOpenChange={setCreatingReminder}
        day={selectedDay}
      />
      {canCreateEvent && (
        <EventFormSheet
          open={creatingEvent}
          onOpenChange={setCreatingEvent}
          defaultDay={selectedDay}
        />
      )}
    </div>
  );
}

function Legend({
  className,
  children,
}: {
  className: string;
  children: React.ReactNode;
}) {
  return (
    <li className="flex items-center gap-1.5">
      <span className={`block h-1 w-4 rounded-full ${className}`} />
      {children}
    </li>
  );
}

function ReminderRow({
  reminder,
  disabled,
  onDelete,
}: {
  reminder: ReminderOut;
  disabled: boolean;
  onDelete: (r: ReminderOut) => void;
}) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-card p-4">
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-1.5 truncate text-sm font-semibold">
          <BellRing className="size-3.5 shrink-0 text-role-tresorier" />
          {reminder.title}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          {format(new Date(reminder.date), "d MMM yyyy · HH:mm", {
            locale: fr,
          })}
        </p>
        {reminder.description && (
          <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">
            {reminder.description}
          </p>
        )}
      </div>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label="Supprimer le rappel"
        disabled={disabled}
        onClick={() => onDelete(reminder)}
      >
        <Trash2 className="size-4" />
      </Button>
    </div>
  );
}
