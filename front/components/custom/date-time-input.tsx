"use client";

import { format, parse } from "date-fns";
import { fr } from "date-fns/locale";
import { CalendarDays, X } from "lucide-react";
import { useState, useSyncExternalStore } from "react";

import { MiniCalendar } from "@/components/custom/mini-calendar";
import { Button } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";

/** The value `<input type="datetime-local">` used: local time, no zone. */
const VALUE = "yyyy-MM-dd'T'HH:mm";

// --- 24 h or AM/PM, remembered per browser ---------------------------------

type Clock = "24h" | "12h";
const CLOCK_KEY = "clock";
const listeners = new Set<() => void>();

function readClock(): Clock {
  return localStorage.getItem(CLOCK_KEY) === "12h" ? "12h" : "24h";
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** The time format, 24 h unless this browser chose AM/PM. */
export function useClock(): [Clock, (clock: Clock) => void] {
  const clock = useSyncExternalStore<Clock>(subscribe, readClock, () => "24h");
  return [
    clock,
    (next) => {
      localStorage.setItem(CLOCK_KEY, next);
      for (const l of listeners) l();
    },
  ];
}

// ---------------------------------------------------------------------------

const pad = (n: number) => String(n).padStart(2, "0");
const MINUTES = Array.from({ length: 12 }, (_, i) => i * 5);

/**
 * A date and a time, in French and in 24 h by default: the browser's own
 * picker follows the system's language, which may well be English with AM/PM.
 * `value` and `onChange` use the `datetime-local` format, "" when empty.
 */
export function DateTimeInput({
  value,
  onChange,
  id,
  clearable = false,
  defaultTime = "09:00",
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  id?: string;
  /** Optional fields (a closing date) can be emptied again. */
  clearable?: boolean;
  /** The time a date gets when it had none. */
  defaultTime?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [clock, setClock] = useClock();
  const parsed = value ? parse(value, VALUE, new Date()) : null;
  const date = parsed && !Number.isNaN(parsed.getTime()) ? parsed : null;
  const hours = date ? date.getHours() : null;
  const minutes = date ? date.getMinutes() : null;

  function set(day: Date, h: number, m: number) {
    const next = new Date(day);
    next.setHours(h, m, 0, 0);
    onChange(format(next, VALUE));
  }

  function pickDay(day: Date) {
    const [h, m] = date
      ? [date.getHours(), date.getMinutes()]
      : defaultTime.split(":").map(Number);
    set(day, h, m);
    setOpen(false);
  }

  // A minute that isn't a multiple of 5 (typed elsewhere) stays selectable.
  const minuteOptions =
    minutes !== null && !MINUTES.includes(minutes)
      ? [...MINUTES, minutes].sort((a, b) => a - b)
      : MINUTES;
  const pm = hours !== null && hours >= 12;
  const hour12 = hours === null ? null : hours % 12 === 0 ? 12 : hours % 12;

  return (
    <div className={cn("flex flex-wrap items-center gap-2", className)}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            id={id}
            type="button"
            variant="outline"
            className={cn(
              "min-w-52 justify-start font-normal",
              !date && "text-muted-foreground"
            )}
          >
            <CalendarDays />
            {date
              ? format(date, "EEE d MMM yyyy", { locale: fr })
              : "Choisir une date"}
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-72" align="start">
          <MiniCalendar
            compact
            initialMonth={date ?? new Date()}
            selectedDay={date ?? undefined}
            onSelectDay={pickDay}
          />
        </PopoverContent>
      </Popover>

      <div className="flex items-center gap-1">
        <Select
          disabled={!date}
          value={
            hours === null
              ? undefined
              : String(clock === "24h" ? hours : hour12)
          }
          onValueChange={(v) => {
            if (!date) return;
            const h = Number(v);
            set(
              date,
              clock === "24h" ? h : (h % 12) + (pm ? 12 : 0),
              minutes ?? 0
            );
          }}
        >
          <SelectTrigger className="w-18" aria-label="Heure">
            <SelectValue placeholder="--" />
          </SelectTrigger>
          <SelectContent>
            {(clock === "24h"
              ? Array.from({ length: 24 }, (_, h) => h)
              : Array.from({ length: 12 }, (_, i) => i + 1)
            ).map((h) => (
              <SelectItem key={h} value={String(h)}>
                {clock === "24h" ? pad(h) : h}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span aria-hidden>:</span>
        <Select
          disabled={!date}
          value={minutes === null ? undefined : String(minutes)}
          onValueChange={(v) => date && set(date, date.getHours(), Number(v))}
        >
          <SelectTrigger className="w-18" aria-label="Minutes">
            <SelectValue placeholder="--" />
          </SelectTrigger>
          <SelectContent>
            {minuteOptions.map((m) => (
              <SelectItem key={m} value={String(m)}>
                {pad(m)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {clock === "12h" && (
          <Select
            disabled={!date}
            value={hours === null ? undefined : pm ? "pm" : "am"}
            onValueChange={(v) =>
              date &&
              set(
                date,
                (date.getHours() % 12) + (v === "pm" ? 12 : 0),
                date.getMinutes()
              )
            }
          >
            <SelectTrigger className="w-20" aria-label="Matin ou après-midi">
              <SelectValue placeholder="--" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="am">AM</SelectItem>
              <SelectItem value="pm">PM</SelectItem>
            </SelectContent>
          </Select>
        )}
      </div>

      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="text-xs text-muted-foreground"
        onClick={() => setClock(clock === "24h" ? "12h" : "24h")}
        title="Format de l’heure, retenu sur cet appareil"
      >
        {clock === "24h" ? "Passer en AM/PM" : "Passer en 24 h"}
      </Button>

      {clearable && date && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Effacer la date"
          onClick={() => onChange("")}
        >
          <X />
        </Button>
      )}
    </div>
  );
}

const DAY = "yyyy-MM-dd";

/**
 * A date alone, with the same French calendar as `DateTimeInput`. `value`,
 * `min`, `max` and `onChange` use the `<input type="date">` format,
 * "" when empty.
 */
export function DateInput({
  value,
  onChange,
  id,
  min,
  max,
  clearable = false,
  size = "default",
  placeholder = "Choisir une date",
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  id?: string;
  min?: string;
  max?: string;
  clearable?: boolean;
  /** `sm` for filter bars. */
  size?: "default" | "sm";
  placeholder?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const parsed = value ? parse(value, DAY, new Date()) : null;
  const date = parsed && !Number.isNaN(parsed.getTime()) ? parsed : null;
  // Compared as strings: both are yyyy-MM-dd.
  const outside = (day: Date) => {
    const key = format(day, DAY);
    return (!!min && key < min) || (!!max && key > max);
  };

  return (
    <div className={cn("flex items-center gap-1", className)}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            id={id}
            type="button"
            variant="outline"
            size={size === "sm" ? "sm" : "default"}
            className={cn(
              "flex-1 justify-start font-normal",
              size === "sm" ? "min-w-36 text-xs" : "min-w-44",
              !date && "text-muted-foreground"
            )}
          >
            <CalendarDays />
            {date
              ? format(date, "EEE d MMM yyyy", { locale: fr })
              : placeholder}
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-72" align="start">
          <MiniCalendar
            compact
            initialMonth={
              date ?? (min ? parse(min, DAY, new Date()) : new Date())
            }
            selectedDay={date ?? undefined}
            isDisabled={min || max ? outside : undefined}
            onSelectDay={(day) => {
              onChange(format(day, DAY));
              setOpen(false);
            }}
          />
        </PopoverContent>
      </Popover>
      {clearable && date && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Effacer la date"
          onClick={() => onChange("")}
        >
          <X />
        </Button>
      )}
    </div>
  );
}
