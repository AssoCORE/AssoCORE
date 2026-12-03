import Link from "next/link";

import { LocalTime } from "@/components/custom/local-time";
import { inAppLink } from "@/lib/format";
import type { NotificationOut } from "@/lib/types";
import { cn } from "@/lib/utils";

export function NotificationItem({
  notification,
}: {
  notification: NotificationOut;
}) {
  const link = inAppLink(notification.link);
  const body = (
    <>
      <span className={cn(!notification.read && "font-semibold")}>
        {notification.message}
      </span>
      <LocalTime
        iso={notification.date}
        pattern="d MMM · HH:mm"
        className="shrink-0 text-xs text-muted-foreground tabular-nums"
      />
    </>
  );
  const box =
    "flex items-start justify-between gap-3 rounded-md border border-border p-4 text-sm";
  return link ? (
    <Link href={link} className={cn(box, "transition-colors hover:bg-muted")}>
      {body}
    </Link>
  ) : (
    <div className={box}>{body}</div>
  );
}
