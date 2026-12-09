"use client";

import { Archive, ArchiveRestore, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { eurosToCents } from "@/components/custom/expense-sheet";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  budgetSummary,
  deleteCategory,
  listCategories,
  saveCategory,
  setAllocation,
} from "@/lib/actions/expenses";
import type { ExpenseCategoryOut } from "@/lib/types";
import { cn } from "@/lib/utils";

const toEuros = (cents: number) => (cents / 100).toFixed(2).replace(".", ",");

/** Categories and their allocation for one fiscal year (#280), finance roles only. */
export function BudgetCategoriesDialog({
  open,
  onOpenChange,
  fiscalYear,
  onChanged,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  fiscalYear: number;
  onChanged: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Catégories et budget {fiscalYear}</DialogTitle>
          <DialogDescription>
            Montant alloué à chaque catégorie pour cet exercice. Une catégorie
            qui a des dépenses s’archive, elle ne se supprime pas.
          </DialogDescription>
        </DialogHeader>
        {open && <Editor fiscalYear={fiscalYear} onChanged={onChanged} />}
      </DialogContent>
    </Dialog>
  );
}

function Editor({
  fiscalYear,
  onChanged,
}: {
  fiscalYear: number;
  onChanged: () => void;
}) {
  const [categories, setCategories] = useState<ExpenseCategoryOut[]>([]);
  const [amounts, setAmounts] = useState<Record<number, string>>({});
  const [names, setNames] = useState<Record<number, string>>({});
  const [newName, setNewName] = useState("");
  const [error, setError] = useState<string | null>(null);

  // Every category, archived ones too, with this year's allocations.
  useEffect(() => {
    let live = true;
    Promise.all([listCategories(true), budgetSummary(fiscalYear)]).then(
      ([cats, summary]) => {
        if (!live) return;
        if (!cats.ok) return setError(cats.error);
        const allocated = new Map(
          (summary.ok ? summary.data.categories : []).map((c) => [
            c.category_id,
            c.allocated_cents,
          ])
        );
        setCategories(cats.data);
        setNames(Object.fromEntries(cats.data.map((c) => [c.id, c.name])));
        setAmounts(
          Object.fromEntries(
            cats.data.map((c) => [c.id, toEuros(allocated.get(c.id) ?? 0)])
          )
        );
      }
    );
    return () => {
      live = false;
    };
  }, [fiscalYear]);

  async function rename(c: ExpenseCategoryOut) {
    const name = names[c.id]?.trim();
    if (!name || name === c.name) return;
    const res = await saveCategory({ id: c.id, name });
    if (!res.ok) {
      setError(res.error);
      setNames((n) => ({ ...n, [c.id]: c.name }));
      return;
    }
    setCategories((cur) => cur.map((x) => (x.id === c.id ? res.data : x)));
    onChanged();
  }

  async function saveAmount(c: ExpenseCategoryOut) {
    const cents = eurosToCents(amounts[c.id] ?? "");
    if (cents === null) return setError(`Montant invalide pour « ${c.name} ».`);
    setError(null);
    const res = await setAllocation(c.id, fiscalYear, cents);
    if (!res.ok) return setError(res.error);
    onChanged();
  }

  async function toggleArchive(c: ExpenseCategoryOut) {
    const res = await saveCategory({ id: c.id, archived: !c.archived });
    if (!res.ok) return setError(res.error);
    setCategories((cur) => cur.map((x) => (x.id === c.id ? res.data : x)));
    onChanged();
  }

  async function remove(c: ExpenseCategoryOut) {
    const res = await deleteCategory(c.id);
    if (!res.ok) return setError(res.error);
    setCategories((cur) => cur.filter((x) => x.id !== c.id));
    onChanged();
  }

  async function add() {
    const res = await saveCategory({ name: newName.trim() });
    if (!res.ok) return setError(res.error);
    setCategories((cur) => [...cur, res.data]);
    setNames((n) => ({ ...n, [res.data.id]: res.data.name }));
    setAmounts((a) => ({ ...a, [res.data.id]: "0,00" }));
    setNewName("");
    onChanged();
  }

  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col gap-2">
        {categories.map((c) => (
          <li
            key={c.id}
            className={cn(
              "flex items-center gap-2",
              c.archived && "opacity-60"
            )}
          >
            <Input
              aria-label={`Nom de la catégorie ${c.name}`}
              value={names[c.id] ?? c.name}
              onChange={(e) =>
                setNames((n) => ({ ...n, [c.id]: e.target.value }))
              }
              onBlur={() => rename(c)}
              className="flex-1"
            />
            <Input
              aria-label={`Budget alloué à ${c.name} en euros`}
              inputMode="decimal"
              value={amounts[c.id] ?? "0,00"}
              onChange={(e) =>
                setAmounts((a) => ({ ...a, [c.id]: e.target.value }))
              }
              onBlur={() => saveAmount(c)}
              disabled={c.archived}
              className="w-28 text-right tabular-nums"
            />
            <span className="text-sm text-muted-foreground">€</span>
            <Button
              variant="ghost"
              size="icon"
              aria-label={
                c.archived ? `Désarchiver ${c.name}` : `Archiver ${c.name}`
              }
              title={c.archived ? "Désarchiver" : "Archiver"}
              onClick={() => toggleArchive(c)}
            >
              {c.archived ? <ArchiveRestore /> : <Archive />}
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="text-destructive hover:text-destructive"
              aria-label={`Supprimer ${c.name}`}
              title="Supprimer (seulement sans dépense)"
              onClick={() => remove(c)}
            >
              <Trash2 />
            </Button>
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <Input
          placeholder="Nouvelle catégorie"
          aria-label="Nouvelle catégorie"
          value={newName}
          maxLength={60}
          onChange={(e) => setNewName(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && newName.trim() && add()}
        />
        <Button variant="outline" onClick={add} disabled={!newName.trim()}>
          <Plus /> Ajouter
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
