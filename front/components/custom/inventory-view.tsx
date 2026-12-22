"use client";

import { format } from "date-fns";
import { fr } from "date-fns/locale";
import {
  Archive,
  HandHelping,
  MapPin,
  Minus,
  Package,
  Pencil,
  Plus,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import {
  BorrowDialog,
  ItemSheet,
  MoveDialog,
  MovementDialog,
  reasonLabel,
  type StockDirection,
} from "@/components/custom/inventory-dialogs";
import { LoansList } from "@/components/custom/loans-list";
import { SearchBar } from "@/components/custom/search-bar";
import { UserImage } from "@/components/custom/user-image";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import {
  deleteItem,
  itemMovements,
  listItems,
  listLoans,
  setItemArchived,
} from "@/lib/actions/inventory";
import { itemPhotoUrl } from "@/lib/inventory";
import { fullName, hasRole, INVENTORY_MANAGERS } from "@/lib/roles";
import type { ItemKind, ItemOut, LoanOut, MovementOut } from "@/lib/types";
import { cn } from "@/lib/utils";

type Tab = "items" | "mine" | "loans";

/**
 * /inventory (#284): everyone reads items and availability and borrows;
 * managers (staff and above) edit, move stock and run the loan queue.
 * Members never see who borrowed what.
 */
export function InventoryView() {
  const me = useAuth();
  const manager = hasRole(me, ...INVENTORY_MANAGERS);
  const [tab, setTab] = useState<Tab>("items");
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<ItemKind | "all">("all");
  const [loanable, setLoanable] = useState(false);
  const [lowStock, setLowStock] = useState(false);
  const [archived, setArchived] = useState(false);
  const [items, setItems] = useState<ItemOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [detail, setDetail] = useState<ItemOut | null>(null);
  const [editing, setEditing] = useState<{ item?: ItemOut } | null>(null);
  const [moving, setMoving] = useState<{
    item: ItemOut;
    direction: StockDirection;
  } | null>(null);
  const [relocating, setRelocating] = useState<ItemOut | null>(null);
  const [borrowing, setBorrowing] = useState<ItemOut | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      listItems({
        q,
        kind: kind === "all" ? undefined : kind,
        loanable,
        lowStock,
        archived,
      }).then((res) => {
        if (!live) return;
        setItems(res.ok ? res.data : []);
        setError(res.ok ? null : res.error);
      });
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q, kind, loanable, lowStock, archived, version]);

  const refresh = () => setVersion((v) => v + 1);
  // The places already in use, suggested as destinations.
  const locations = useMemo(
    () =>
      [
        ...new Set(
          (items ?? []).flatMap((i) => (i.location ? [i.location] : []))
        ),
      ].sort(),
    [items]
  );
  const tabs: { id: Tab; label: string }[] = [
    { id: "items", label: "Objets" },
    { id: "mine", label: "Mes emprunts" },
    ...(manager ? [{ id: "loans" as const, label: "Prêts" }] : []),
  ];

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <header className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">Inventaire</h1>
        <div className="ml-auto flex gap-1" role="tablist">
          {tabs.map((t) => (
            <Button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              size="sm"
              variant={tab === t.id ? "secondary" : "ghost"}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </Button>
          ))}
        </div>
      </header>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      {tab === "items" ? (
        <Card className="min-h-0 flex-1">
          <CardContent className="flex flex-col gap-3 p-4 md:p-6">
            <div className="flex flex-wrap items-center gap-3">
              <SearchBar
                className="min-w-48 flex-1"
                value={q}
                onChange={setQ}
                placeholder="Rechercher un objet, un emplacement…"
              />
              {manager && (
                <Button onClick={() => setEditing({})}>
                  <Plus /> Nouvel objet
                </Button>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <Select
                value={kind}
                onValueChange={(v) => setKind(v as ItemKind | "all")}
              >
                <SelectTrigger size="sm" className="w-44" aria-label="Type">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">Tous les types</SelectItem>
                  <SelectItem value="equipment">Matériel</SelectItem>
                  <SelectItem value="consumable">Consommables</SelectItem>
                </SelectContent>
              </Select>
              <Label className="flex items-center gap-2">
                <Switch checked={loanable} onCheckedChange={setLoanable} />
                Empruntables
              </Label>
              <Label className="flex items-center gap-2">
                <Switch checked={lowStock} onCheckedChange={setLowStock} />
                Stock bas
              </Label>
              {manager && (
                <Label className="flex items-center gap-2">
                  <Switch checked={archived} onCheckedChange={setArchived} />
                  Archivés
                </Label>
              )}
            </div>

            {items === null ? (
              <Skeleton className="h-40" />
            ) : items.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">
                Aucun objet.
              </p>
            ) : (
              <ul className="divide-y">
                {items.map((i) => (
                  <li key={i.id} className="flex items-center gap-3 py-2">
                    <span className="flex size-11 shrink-0 items-center justify-center overflow-hidden rounded-md bg-muted">
                      {i.has_photo ? (
                        <UserImage
                          src={itemPhotoUrl(i)}
                          alt=""
                          className="size-full object-cover"
                        />
                      ) : (
                        <Package className="size-5 text-muted-foreground" />
                      )}
                    </span>
                    <button
                      type="button"
                      className="flex min-w-0 flex-1 flex-col text-left"
                      onClick={() => setDetail(i)}
                    >
                      <span className="truncate font-medium hover:underline">
                        {i.name}
                      </span>
                      <span className="truncate text-xs text-muted-foreground">
                        {i.kind === "equipment" ? "Matériel" : "Consommable"}
                        {i.location && ` · ${i.location}`}
                      </span>
                    </button>
                    <span
                      className={cn(
                        "flex items-center gap-1 text-sm tabular-nums",
                        i.low_stock && "font-medium text-destructive"
                      )}
                    >
                      {i.low_stock && <TriangleAlert className="size-3.5" />}
                      {i.available}/{i.quantity} {i.unit}
                    </span>
                    {i.loanable && !i.archived && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={i.available < 1}
                        onClick={() => setBorrowing(i)}
                      >
                        <HandHelping />
                        <span className="hidden sm:inline">Emprunter</span>
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <p className="text-xs text-muted-foreground">
              Disponible / possédé : le reste est réservé ou en prêt.
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="p-4 md:p-6">
            <LoansList
              mode={tab === "mine" ? "mine" : "manage"}
              version={version}
              onChanged={refresh}
            />
          </CardContent>
        </Card>
      )}

      <ItemDetailDialog
        item={detail}
        manager={manager}
        onOpenChange={(v) => !v && setDetail(null)}
        onEdit={(i) => {
          setDetail(null);
          setEditing({ item: i });
        }}
        onStock={(i, direction) => {
          setDetail(null);
          setMoving({ item: i, direction });
        }}
        onRelocate={(i) => {
          setDetail(null);
          setRelocating(i);
        }}
        onDelete={async (i) => {
          if (
            !window.confirm(
              `Supprimer « ${i.name} » et tout son historique ? Archivez-le plutôt pour le garder.`
            )
          )
            return;
          const res = await deleteItem(i.id);
          if (!res.ok) return setError(res.error);
          setDetail(null);
          refresh();
        }}
        onBorrow={(i) => {
          setDetail(null);
          setBorrowing(i);
        }}
        onArchive={async (i) => {
          const res = await setItemArchived(i.id, !i.archived);
          if (!res.ok) return setError(res.error);
          setDetail(null);
          refresh();
        }}
      />
      {manager && (
        <ItemSheet
          open={editing !== null}
          onOpenChange={(v) => !v && setEditing(null)}
          item={editing?.item}
          onSaved={() => {
            setEditing(null);
            refresh();
          }}
        />
      )}
      <MovementDialog
        item={moving?.item ?? null}
        direction={moving?.direction}
        onOpenChange={(v) => !v && setMoving(null)}
        onSaved={() => {
          setMoving(null);
          refresh();
        }}
      />
      <MoveDialog
        item={relocating}
        locations={locations}
        onOpenChange={(v) => !v && setRelocating(null)}
        onSaved={(target) => {
          setRelocating(null);
          // Where the units went.
          setDetail(target);
          refresh();
        }}
      />
      <BorrowDialog
        item={borrowing}
        canLendDirectly={manager}
        onOpenChange={(v) => !v && setBorrowing(null)}
        onSaved={(loan) => {
          setBorrowing(null);
          setTab(loan.status === "out" ? "loans" : "mine");
          refresh();
        }}
      />
    </div>
  );
}

function ItemDetailDialog({
  item,
  manager,
  onOpenChange,
  onEdit,
  onStock,
  onRelocate,
  onDelete,
  onBorrow,
  onArchive,
}: {
  item: ItemOut | null;
  manager: boolean;
  onOpenChange: (open: boolean) => void;
  onEdit: (i: ItemOut) => void;
  onStock: (i: ItemOut, direction: StockDirection) => void;
  onRelocate: (i: ItemOut) => void;
  onDelete: (i: ItemOut) => void;
  onBorrow: (i: ItemOut) => void;
  onArchive: (i: ItemOut) => void;
}) {
  const [movements, setMovements] = useState<MovementOut[] | null>(null);
  const [returns, setReturns] = useState<LoanOut[]>([]);

  useEffect(() => {
    if (!item || !manager) return;
    let live = true;
    itemMovements(item.id).then(
      (res) => live && setMovements(res.ok ? res.data : [])
    );
    // The state things came back in, newest first.
    listLoans({ itemId: item.id }).then(
      (res) =>
        live &&
        setReturns(res.ok ? res.data.filter((l) => l.condition_note) : [])
    );
    return () => {
      live = false;
      setMovements(null);
      setReturns([]);
    };
  }, [item, manager]);

  return (
    <Dialog open={item !== null} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        {item && (
          <>
            <DialogHeader>
              <DialogTitle className="pr-6">{item.name}</DialogTitle>
              <DialogDescription>
                {item.kind === "equipment" ? "Matériel" : "Consommable"}
                {item.location && ` · ${item.location}`}
                {item.archived && " · archivé"}
              </DialogDescription>
            </DialogHeader>
            <div className="flex gap-4">
              {item.has_photo && (
                <UserImage
                  src={itemPhotoUrl(item)}
                  alt={item.name}
                  className="size-28 shrink-0 rounded-md border object-cover"
                />
              )}
              <dl className="grid flex-1 grid-cols-2 gap-2 text-sm">
                <Field label="Disponible">
                  <span
                    className={cn(
                      "text-lg font-bold",
                      item.low_stock && "text-destructive"
                    )}
                  >
                    {item.available} {item.unit}
                  </span>
                </Field>
                <Field label="Possédé">
                  {item.quantity} {item.unit}
                </Field>
                {item.low_stock_threshold !== null && (
                  <Field label="Alerte sous">{item.low_stock_threshold}</Field>
                )}
                <Field label="Responsable">
                  {item.responsible
                    ? fullName(item.responsible)
                    : "Les gestionnaires"}
                </Field>
                {item.description && (
                  <div className="col-span-2">
                    <Field label="Description">{item.description}</Field>
                  </div>
                )}
              </dl>
            </div>

            <div className="flex flex-wrap gap-2">
              {item.loanable && !item.archived && (
                <Button
                  size="sm"
                  disabled={item.available < 1}
                  onClick={() => onBorrow(item)}
                >
                  <HandHelping /> Emprunter
                </Button>
              )}
              {manager && (
                <>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => onStock(item, "in")}
                  >
                    <Plus /> Ajouter
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => onStock(item, "out")}
                  >
                    <Minus /> Retirer
                  </Button>
                  {!item.archived && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={item.available < 1}
                      onClick={() => onRelocate(item)}
                    >
                      <MapPin /> Déplacer
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => onEdit(item)}
                  >
                    <Pencil /> Modifier
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => onArchive(item)}
                  >
                    <Archive /> {item.archived ? "Désarchiver" : "Archiver"}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-destructive hover:text-destructive"
                    onClick={() => onDelete(item)}
                  >
                    <Trash2 /> Supprimer
                  </Button>
                </>
              )}
            </div>

            {manager && (
              <section className="flex flex-col gap-2 border-t pt-3">
                <h3 className="text-sm font-medium">Historique du stock</h3>
                {movements === null ? (
                  <Skeleton className="h-12" />
                ) : movements.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    Aucun mouvement.
                  </p>
                ) : (
                  <ul className="flex max-h-48 flex-col gap-1 overflow-y-auto text-sm">
                    {movements.map((m) => (
                      <li key={m.id} className="flex items-center gap-2">
                        <span className="w-16 shrink-0 text-xs text-muted-foreground">
                          {format(new Date(m.created_at), "d MMM", {
                            locale: fr,
                          })}
                        </span>
                        <span
                          className={cn(
                            "w-12 shrink-0 text-right font-medium tabular-nums",
                            m.delta > 0 ? "text-primary" : "text-destructive"
                          )}
                        >
                          {m.delta > 0 ? `+${m.delta}` : m.delta}
                        </span>
                        <span className="flex-1 truncate">
                          {reasonLabel[m.reason]}
                          {m.note && (
                            <span className="text-muted-foreground">
                              {" "}
                              · {m.note}
                            </span>
                          )}
                          {m.expense_id && (
                            <span className="text-muted-foreground">
                              {" "}
                              · dépense n°{m.expense_id}
                            </span>
                          )}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {m.user?.firstname ?? ""}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            )}
            {manager && returns.length > 0 && (
              <section className="flex flex-col gap-2 border-t pt-3">
                <h3 className="text-sm font-medium">État au retour</h3>
                <ul className="flex max-h-40 flex-col gap-1 overflow-y-auto text-sm">
                  {returns.map((l) => (
                    <li key={l.id} className="flex gap-2">
                      <span className="w-16 shrink-0 text-xs text-muted-foreground">
                        {format(new Date(l.returned_at ?? l.due_at), "d MMM", {
                          locale: fr,
                        })}
                      </span>
                      <span className="flex-1">
                        {l.condition_note}
                        <span className="text-muted-foreground">
                          {" "}
                          ·{" "}
                          {l.borrower
                            ? fullName(l.borrower)
                            : (l.borrower_name ?? "Emprunteur supprimé")}
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
