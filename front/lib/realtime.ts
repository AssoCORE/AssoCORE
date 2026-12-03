// Client-side real-time channel (A0, #215). The backend's `GET /realtime/stream`
// (#216) sends `event: <type>` + `data: <json>`; events are invalidation hints,
// never the only copy of the data, and there is no replay: after a reconnect a
// page refetches over REST.
//
// One connection per tab, shared by every `useRealtime()` caller. Until #216
// merges the connection is `mockSource`, which only carries events the mock
// features emit themselves through `emitMock()`. Wiring A0 means adding
// `app/api/realtime/route.ts` (runtime "nodejs", dynamic "force-dynamic",
// unbuffered pipe of the backend stream) and setting `source = eventSource`.

export type RealtimeEvent = { type: string; data: unknown };

type Listener = (event: RealtimeEvent) => void;

type Source = {
  /** Opens the connection; `onOpen` fires on every (re)connect. Returns close(). */
  open(onEvent: Listener, onOpen: (reconnected: boolean) => void): () => void;
};

/** Every event type a page may subscribe to; extend it with each feature. */
export const REALTIME_TYPES = [
  "notification",
  "message",
  "conversation",
  "poll",
  "feed",
] as const;

// --- Sources ---------------------------------------------------------------

const mockListeners = new Set<Listener>();

/** Lets mock features simulate another member's action arriving live. */
export function emitMock(type: string, data: unknown) {
  for (const l of mockListeners) l({ type, data });
}

const mockSource: Source = {
  open(onEvent, onOpen) {
    mockListeners.add(onEvent);
    onOpen(false);
    return () => mockListeners.delete(onEvent);
  },
};

/**
 * The real transport, for when #216 lands. The backend closes the stream at the
 * access token's expiry; EventSource then reconnects by itself, and the request
 * goes through proxy.ts, which refreshes the cookie first. A 401 (refresh token
 * dead too) closes the stream for good: the next navigation lands on /login.
 */
export const eventSource: Source = {
  open(onEvent, onOpen) {
    let opened = false;
    const es = new EventSource("/api/realtime");
    es.onopen = () => {
      onOpen(opened);
      opened = true;
    };
    for (const type of REALTIME_TYPES) {
      es.addEventListener(type, (e) => {
        try {
          onEvent({ type, data: JSON.parse((e as MessageEvent).data) });
        } catch {
          // A malformed hint is dropped; the next refetch catches up.
        }
      });
    }
    return () => es.close();
  },
};

const source: Source = mockSource;

// --- Shared connection -----------------------------------------------------

const listeners = new Set<Listener>();
const reconnectListeners = new Set<() => void>();
let close: (() => void) | null = null;

function ensureOpen() {
  if (close) return;
  close = source.open(
    (event) => {
      for (const l of listeners) l(event);
    },
    (reconnected) => {
      if (reconnected) for (const r of reconnectListeners) r();
    }
  );
}

/** Subscribes; the last unsubscribe closes the connection. */
export function subscribe(listener: Listener, onReconnect?: () => void) {
  listeners.add(listener);
  if (onReconnect) reconnectListeners.add(onReconnect);
  ensureOpen();
  return () => {
    listeners.delete(listener);
    if (onReconnect) reconnectListeners.delete(onReconnect);
    if (listeners.size === 0 && close) {
      close();
      close = null;
    }
  };
}
