"use client";

import { useEffect, useRef } from "react";

import { type RealtimeEvent, subscribe } from "@/lib/realtime";

/**
 * Calls `onEvent` for each real-time event whose type is in `types`, and
 * `onReconnect` after the stream comes back, when the page should refetch
 * whatever it shows since events missed while disconnected are not replayed.
 *
 * The callbacks may change on every render: the subscription itself doesn't.
 */
export function useRealtime(
  types: readonly string[],
  onEvent: (event: RealtimeEvent) => void,
  onReconnect?: () => void
) {
  const latest = useRef({ onEvent, onReconnect });
  useEffect(() => {
    latest.current = { onEvent, onReconnect };
  });

  const key = types.join(",");
  useEffect(() => {
    const wanted = new Set(key.split(","));
    return subscribe(
      (event) => {
        if (wanted.has(event.type)) latest.current.onEvent(event);
      },
      () => latest.current.onReconnect?.()
    );
  }, [key]);
}
