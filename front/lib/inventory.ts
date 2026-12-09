import type { ItemOut } from "@/lib/types";

/** Through the BFF; `updated_at` busts the cache after a new photo. */
export const itemPhotoUrl = (item: Pick<ItemOut, "id" | "updated_at">) =>
  `/api/media/inventory/${item.id}/photo?v=${encodeURIComponent(item.updated_at)}`;
