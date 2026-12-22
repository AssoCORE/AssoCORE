"use client";

import { useCallback, useEffect, useState } from "react";

import { listRegistrants } from "@/lib/actions";
import type { RegistrantOut } from "@/lib/types";

type State = { registrants: RegistrantOut[] | null; error: string | null };

/**
 * An event's registrants with their check-in, for its organisers. `EventOut` only
 * carries counts: names come from `GET /event/{id}/registrants`, which answers 403
 * to anyone else, so pass `enabled: false` for them.
 */
export function useRegistrants(eventId: number, enabled: boolean) {
  const [state, setState] = useState<State>({
    registrants: null,
    error: null,
  });

  const load = useCallback(async (): Promise<State> => {
    const res = await listRegistrants(eventId);
    return res.ok
      ? { registrants: res.data.items, error: null }
      : { registrants: null, error: res.error };
  }, [eventId]);

  useEffect(() => {
    if (!enabled) return;
    let live = true;
    load().then((next) => {
      if (live) setState(next);
    });
    return () => {
      live = false;
    };
  }, [enabled, load]);

  const reload = useCallback(async () => setState(await load()), [load]);

  return { ...state, reload };
}
