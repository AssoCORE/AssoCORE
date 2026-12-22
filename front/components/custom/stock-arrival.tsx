"use client";

import { PackagePlus } from "lucide-react";
import { useEffect, useState } from "react";

import { MovementDialog } from "@/components/custom/inventory-dialogs";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { listItems } from "@/lib/actions/inventory";
import type { ItemOut } from "@/lib/types";

/**
 * "Enregistrer l'arrivée en stock" on a paid purchase (#289): a `purchase`
 * movement that references the expense. Neither side requires the other.
 */
export function StockArrival({ expenseId }: { expenseId: number }) {
  const [items, setItems] = useState<ItemOut[]>([]);
  useEffect(() => {
    let live = true;
    listItems({}).then((res) => live && res.ok && setItems(res.data));
    return () => {
      live = false;
    };
  }, []);
  const [itemId, setItemId] = useState<string>("");
  const [moving, setMoving] = useState<ItemOut | null>(null);
  const [done, setDone] = useState<string[]>([]);

  return (
    <section className="flex flex-col gap-2 rounded-md border p-3">
      <h3 className="flex items-center gap-1.5 text-sm font-medium">
        <PackagePlus className="size-4" /> Arrivée en stock
      </h3>
      <div className="flex flex-wrap gap-2">
        <Select value={itemId} onValueChange={setItemId}>
          <SelectTrigger className="w-56" aria-label="Objet reçu">
            <SelectValue placeholder="Objet de l’inventaire…" />
          </SelectTrigger>
          <SelectContent>
            {items.map((i) => (
              <SelectItem key={i.id} value={String(i.id)}>
                {i.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button
          size="sm"
          variant="outline"
          disabled={!itemId}
          onClick={() =>
            setMoving(items.find((i) => String(i.id) === itemId) ?? null)
          }
        >
          Enregistrer l’arrivée
        </Button>
      </div>
      {done.length > 0 && (
        <p className="text-xs text-primary">
          Ajouté au stock : {done.join(", ")}.
        </p>
      )}
      <MovementDialog
        item={moving}
        defaultReason="purchase"
        expenseId={expenseId}
        onOpenChange={(v) => !v && setMoving(null)}
        onSaved={(i) => {
          setDone((d) => [...d, i.name]);
          setMoving(null);
          setItemId("");
        }}
      />
    </section>
  );
}
