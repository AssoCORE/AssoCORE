import type { Metadata } from "next";
import { InventoryView } from "@/components/custom/inventory-view";

export const metadata: Metadata = { title: "Inventaire" };

// Every account reads and borrows; managers act inside the view (#284).
export default function InventoryPage() {
  return <InventoryView />;
}
