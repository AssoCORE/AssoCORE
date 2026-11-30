import { format, formatDistanceToNow, isSameDay } from "date-fns";
import { fr } from "date-fns/locale";

/**
 * Parses a timestamp the backend generated itself (`datetime.now(timezone.utc)`,
 * e.g. a notification's `date`). It is UTC but serialized without an offset, so
 * `new Date()` alone would read it as local time and shift it by the UTC offset.
 * Dates a user typed in (event, reminder) are naive local times: use `new Date()`.
 */
export function parseServerDate(iso: string): Date {
  return new Date(/[zZ]|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
}

export function formatBytes(bytes: number): string {
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  const value = bytes / 1024 ** i;
  const formatted =
    value >= 10 || i === 0 ? Math.round(value).toString() : value.toFixed(1);
  return `${formatted} ${units[i]}`;
}

export function formatRelativeFromNow(date: Date): string {
  return `Il y a ${formatDistanceToNow(date, { locale: fr })}`;
}

export function formatEuros(amount: number): string {
  return new Intl.NumberFormat("fr-FR", {
    style: "currency",
    currency: "EUR",
    maximumFractionDigits: 0,
  }).format(amount);
}

export function formatEventRange(
  event: { start_date: string; end_date: string },
  dayFormat = "d MMMM yyyy"
): string {
  const start = new Date(event.start_date);
  const end = new Date(event.end_date);
  const day = format(start, dayFormat, { locale: fr });
  if (isSameDay(start, end)) {
    return `${day} · ${format(start, "HH:mm")} à ${format(end, "HH:mm")}`;
  }
  return `${day} ${format(start, "HH:mm")} → ${format(end, dayFormat, { locale: fr })} ${format(end, "HH:mm")}`;
}

const unitLabel = {
  days: ["jour", "jours"],
  months: ["mois", "mois"],
  years: ["an", "ans"],
} as const;

/** "12 mois", "1 an", "30 jours". */
export function formatDuration(
  value: number,
  unit: "days" | "months" | "years"
) {
  return `${value} ${unitLabel[unit][value > 1 ? 1 : 0]}`;
}

/**
 * A notification's `link` (#238) as an in-app path, or null. Only same-origin
 * paths are followed: never "//host" or a scheme.
 */
export function inAppLink(link: string | null | undefined) {
  if (
    !link ||
    !link.startsWith("/") ||
    link.startsWith("//") ||
    link.startsWith("/\\")
  )
    return null;
  return link;
}
