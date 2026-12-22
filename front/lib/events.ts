import type { EventOut } from "@/lib/types";

/** Through the BFF; `photo_version` changes with each picture. */
export const eventPhotoUrl = (event: Pick<EventOut, "id" | "photo_version">) =>
  `/api/media/event/${event.id}/photo?v=${encodeURIComponent(event.photo_version ?? "")}`;

/** The backend's `PHOTO_MAX_BYTES`. */
export const EVENT_PHOTO_MAX_BYTES = 10 * 1024 * 1024;

/** "12/30", or "12" without a limit. */
export const participants = (
  event: Pick<EventOut, "registered_count" | "registrations_limits">
) =>
  event.registrations_limits === null
    ? `${event.registered_count}`
    : `${event.registered_count}/${event.registrations_limits}`;
