"use client";

import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { useRealtime } from "@/hooks/use-realtime";
import { inAppLink } from "@/lib/format";
import type { NotificationOut } from "@/lib/types";

/**
 * A toast for each notification that arrives while the app is open (#112),
 * with "Ouvrir" when it carries a link, then a refresh so the topbar's list
 * and unread count catch up. Driven by the `notification` real-time event,
 * so it lights up once #216 streams them.
 */
export function useNotificationToasts() {
  const router = useRouter();
  useRealtime(
    ["notification"],
    (event) => {
      const n = event.data as Partial<NotificationOut> | null;
      if (n?.message) {
        const link = inAppLink(n.link);
        toast(n.message, {
          action: link
            ? { label: "Ouvrir", onClick: () => router.push(link) }
            : undefined,
        });
      }
      router.refresh();
    },
    () => router.refresh()
  );
}
