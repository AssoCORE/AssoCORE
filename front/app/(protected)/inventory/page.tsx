import { InventoryView } from "@/components/custom/inventory-view";

// Every account reads and borrows; managers act inside the view (#284).
export default function InventoryPage() {
  return <InventoryView />;
}
