// Client-side real-time channel (A0, #215), fed by the backend's
// `GET /realtime/stream` (#216) through the BFF route `/api/realtime`. Events
// are invalidation hints carrying IDs only, never the only copy of the data,
// and there is no replay: after a reconnect a page refetches over REST.
//
// One connection per tab, shared by every `useRealtime()` caller.

/**
 * `type` is the feature group a page subscribes to (`message`, `feed`…);
 * `name` the backend's event (`message.created`, `post.updated`…).
 */
export type RealtimeEvent = { type: string; name: string; data: unknown };

type Listener = (event: RealtimeEvent) => void;

/** The backend's event names, by the group pages subscribe to. */
const EVENTS: Record<string, string[]> = {
  notification: ["notification"],
  message: ["message.created", "message.updated", "message.deleted"],
  conversation: ["conversation.updated"],
  feed: [
    "post.created",
    "post.updated",
    "post.deleted",
    "comment.created",
    "comment.updated",
    "comment.deleted",
  ],
  poll: ["poll.updated", "poll.closed", "poll.deleted", "poll_results"],
};

export const REALTIME_TYPES = Object.keys(EVENTS);

// --- Topics ------------------------------------------------------------------

// Your own channel needs no topic; the feed's do (`feed:all`, `feed:<role>`,
// set by the app shell) and so do polls (`poll:<id>`, set by the polls page).
// Each caller owns a named set; the stream follows their union (20 at most).
const topicSets = new Map<string, string[]>();
let topics: string[] = [];

/** Sets the topics of one set (`feed`, `polls`…); reconnects if the union changed. */
export function setRealtimeTopics(set: string, next: string[]) {
  topicSets.set(set, next);
  const sorted = [...new Set([...topicSets.values()].flat())]
    .sort()
    .slice(0, 20);
  if (sorted.join(",") === topics.join(",")) return;
  topics = sorted;
  if (close) {
    close();
    close = null;
    if (listeners.size > 0) ensureOpen();
  }
}

// --- Transport ---------------------------------------------------------------

/**
 * Opens the stream and keeps it open. The backend ends it at the access
 * token's expiry (`expired`); EventSource can't see a 401 either, so on any
 * end or error the connection is closed, the cookies refreshed, and the
 * stream reopened, backing off up to 30 s. A refresh that answers 401 (the
 * session is over) stops for good: the next navigation lands on /login.
 */
function open(
  onEvent: (name: string, data: unknown) => void,
  onReady: (reconnected: boolean) => void
) {
  let es: EventSource | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let stopped = false;
  let readyOnce = false;
  let delay = 1000;

  const restart = async () => {
    es?.close();
    es = null;
    if (stopped) return;
    const res = await fetch("/api/auth/refresh", { method: "POST" }).catch(
      () => null
    );
    if (stopped || res?.status === 401) return;
    timer = setTimeout(connect, delay);
    delay = Math.min(delay * 2, 30_000);
  };

  function connect() {
    const query = new URLSearchParams(topics.map((t) => ["topic", t]));
    es = new EventSource(`/api/realtime?${query}`);
    es.addEventListener("ready", () => {
      delay = 1000;
      onReady(readyOnce);
      readyOnce = true;
    });
    es.addEventListener("expired", () => void restart());
    es.onerror = () => void restart();
    for (const name of Object.values(EVENTS).flat()) {
      es.addEventListener(name, (e) => {
        try {
          onEvent(name, JSON.parse((e as MessageEvent).data));
        } catch {
          // A malformed hint is dropped; the next refetch catches up.
        }
      });
    }
  }

  connect();
  return () => {
    stopped = true;
    if (timer) clearTimeout(timer);
    es?.close();
  };
}

// --- Shared connection -------------------------------------------------------

const groupOf = new Map(
  Object.entries(EVENTS).flatMap(([group, names]) =>
    names.map((n) => [n, group] as const)
  )
);

const listeners = new Set<Listener>();
const reconnectListeners = new Set<() => void>();
let close: (() => void) | null = null;

function ensureOpen() {
  if (close) return;
  close = open(
    (name, data) => {
      const event = { type: groupOf.get(name) ?? name, name, data };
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
