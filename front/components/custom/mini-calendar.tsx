"use client";

import {
  addMonths,
  eachDayOfInterval,
  endOfMonth,
  endOfWeek,
  format,
  isSameDay,
  isSameMonth,
  isToday,
  startOfDay,
  startOfMonth,
  startOfWeek,
  subMonths,
} from "date-fns";
import { fr } from "date-fns/locale";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export type MarkedDay = {
  date: Date;
  /** The last day, for something lasting several days: a bar spans them. */
  end?: Date;
  tone: "green" | "purple" | "red" | "amber" | "blue";
};

const toneClass: Record<MarkedDay["tone"], string> = {
  green: "bg-primary",
  purple: "bg-role-president",
  red: "bg-brand-red",
  amber: "bg-role-tresorier",
  blue: "bg-role-user",
};

// Bars stack in lanes under the day numbers; past these, they are left out.
const MAX_LANES = 3;

const dayKey = (d: Date) => format(d, "yyyy-MM-dd");

/**
 * Per day, the mark in each lane. Each mark keeps one lane for all its days,
 * the first one free, so a bar spanning days stays on one line.
 */
function layOut(marks: MarkedDay[], from: Date, to: Date) {
  const lanes: Date[] = []; // per lane, the last day taken
  const byDay = new Map<string, (MarkedDay | undefined)[]>();
  const sorted = marks
    .map((m) => ({
      mark: m,
      start: startOfDay(m.date),
      end: startOfDay(m.end && m.end > m.date ? m.end : m.date),
    }))
    .filter((m) => m.end >= from && m.start <= to)
    .sort(
      (a, b) =>
        a.start.getTime() - b.start.getTime() ||
        b.end.getTime() - a.end.getTime()
    );
  for (const { mark, start, end } of sorted) {
    let lane = lanes.findIndex((last) => last < start);
    if (lane === -1) lane = lanes.push(end) - 1;
    else lanes[lane] = end;
    if (lane >= MAX_LANES) continue;
    const first = start < from ? from : start;
    const last = end > to ? to : end;
    for (const day of eachDayOfInterval({ start: first, end: last })) {
      const row = byDay.get(dayKey(day)) ?? [];
      row[lane] = mark;
      byDay.set(dayKey(day), row);
    }
  }
  return { byDay, count: Math.min(lanes.length, MAX_LANES) };
}

export function MiniCalendar({
  initialMonth = new Date(),
  markedDays = [],
  onSelectDay,
  selectedDay,
  compact = false,
  isDisabled,
}: {
  initialMonth?: Date;
  markedDays?: MarkedDay[];
  onSelectDay?: (day: Date) => void;
  selectedDay?: Date;
  /** Days that can't be picked (before a minimum date…). */
  isDisabled?: (day: Date) => boolean;
  /** The date picker's size: a smaller title, tighter rows. */
  compact?: boolean;
}) {
  const [month, setMonth] = useState<Date>(startOfMonth(initialMonth));

  const days = useMemo(() => {
    const start = startOfWeek(startOfMonth(month), { weekStartsOn: 1 });
    const end = endOfWeek(endOfMonth(month), { weekStartsOn: 1 });
    return eachDayOfInterval({ start, end });
  }, [month]);
  const { byDay, count } = useMemo(
    () => layOut(markedDays, days[0], days[days.length - 1]),
    [markedDays, days]
  );

  const weekDays = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="text-primary hover:bg-primary/10"
          onClick={() => setMonth(subMonths(month, 1))}
          aria-label="Mois précédent"
        >
          <ChevronLeft className="size-6" />
        </Button>
        <h2
          className={cn(
            "font-bold uppercase tracking-wide text-primary",
            compact ? "text-sm" : "text-2xl"
          )}
        >
          {format(
            month,
            // The year only when it isn't this one.
            month.getFullYear() === new Date().getFullYear()
              ? "MMMM"
              : "MMMM yyyy",
            { locale: fr }
          )}
        </h2>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="text-primary hover:bg-primary/10"
          onClick={() => setMonth(addMonths(month, 1))}
          aria-label="Mois suivant"
        >
          <ChevronRight className="size-6" />
        </Button>
      </div>

      <div className="grid grid-cols-7 border-b border-border pb-2 text-center text-sm font-medium text-muted-foreground">
        {weekDays.map((wd) => (
          <span key={wd}>{wd}</span>
        ))}
      </div>

      <div className={cn("grid grid-cols-7", compact ? "gap-y-1" : "gap-y-3")}>
        {days.map((day) => {
          const inMonth = isSameMonth(day, month);
          const selected = selectedDay && isSameDay(day, selectedDay);
          const row = byDay.get(dayKey(day)) ?? [];
          const marks = row.filter(Boolean).length;
          const disabled = isDisabled?.(day) ?? false;
          return (
            <div key={day.toISOString()} className="flex flex-col gap-1">
              <button
                type="button"
                disabled={disabled}
                onClick={() => onSelectDay?.(day)}
                className={cn(
                  "mx-auto flex size-9 items-center justify-center rounded-md text-sm tabular-nums transition disabled:pointer-events-none disabled:opacity-30",
                  inMonth ? "text-foreground" : "text-muted-foreground/50",
                  isToday(day) && "ring-1 ring-primary font-semibold",
                  selected && "bg-primary/10 font-semibold text-primary",
                  "hover:bg-primary/5"
                )}
              >
                <span className="sr-only">
                  {format(day, "EEEE d MMMM yyyy", { locale: fr })}
                  {isToday(day) && ", aujourd’hui"}
                  {marks > 0 && `, ${marks} élément${marks > 1 ? "s" : ""}`}
                </span>
                <span aria-hidden>{format(day, "dd")}</span>
              </button>
              {count > 0 && (
                <div className="flex flex-col gap-0.5" aria-hidden>
                  {Array.from({ length: count }, (_, lane) => (
                    <Bar
                      // biome-ignore lint/suspicious/noArrayIndexKey: lanes are positions
                      key={lane}
                      mark={row[lane]}
                      day={day}
                      faded={!inMonth}
                    />
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** One lane of a day: a dot for a single day, else a piece of a bar, rounded where it starts or ends and at the week's edges. */
function Bar({
  mark,
  day,
  faded,
}: {
  mark?: MarkedDay;
  day: Date;
  faded: boolean;
}) {
  if (!mark) return <span className="block h-1" />;
  const end = mark.end && mark.end > mark.date ? mark.end : mark.date;
  const first = isSameDay(day, mark.date);
  const last = isSameDay(day, end);
  const weekday = day.getDay(); // 1 Monday … 0 Sunday
  return (
    <span
      className={cn(
        "block h-1",
        toneClass[mark.tone],
        faded && "opacity-40",
        first && last
          ? "mx-auto w-4 rounded-full"
          : cn(
              (first || weekday === 1) && "ml-2 rounded-l-full",
              (last || weekday === 0) && "mr-2 rounded-r-full"
            )
      )}
    />
  );
}
