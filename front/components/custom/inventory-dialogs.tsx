"use client";

import { ImagePlus, Minus, Plus, X } from "lucide-react";
import { useId, useRef, useState } from "react";

import { MemberSearch } from "@/components/custom/member-search";
import { UserImage } from "@/components/custom/user-image";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  moveItem,
  recordMovement,
  requestLoan,
  saveItem,
  setItemPhoto,
} from "@/lib/actions/inventory";
import { fitImage } from "@/lib/images";
import { ITEM_PHOTO_MAX_BYTES, itemPhotoUrl } from "@/lib/inventory";
import { fullName } from "@/lib/roles";
import type {
  ItemKind,
  ItemOut,
  LoanOut,
  MemberCard,
  MovementReason,
} from "@/lib/types";
import { cn } from "@/lib/utils";

export const reasonLabel: Record<MovementReason, string> = {
  purchase: "Achat / arrivée",
  use: "Utilisation",
  loss: "Perte / casse",
  adjustment: "Correction d’inventaire",
  move: "Déplacement",
};

/** Create or edit an item (#285). Owned quantity changes only through movements. */
export function ItemSheet({
  open,
  onOpenChange,
  item,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  item?: ItemOut;
  onSaved: (item: ItemOut) => void;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{item ? "Modifier l’objet" : "Nouvel objet"}</SheetTitle>
          <SheetDescription>
            Visible par tous les membres, avec sa disponibilité.
          </SheetDescription>
        </SheetHeader>
        {open && (
          <ItemForm
            item={item}
            onSaved={onSaved}
            onCancel={() => onOpenChange(false)}
          />
        )}
      </SheetContent>
    </Sheet>
  );
}

function ItemForm({
  item,
  onSaved,
  onCancel,
}: {
  item?: ItemOut;
  onSaved: (item: ItemOut) => void;
  onCancel: () => void;
}) {
  const ids = {
    name: useId(),
    desc: useId(),
    loc: useId(),
    unit: useId(),
    qty: useId(),
    low: useId(),
  };
  const fileInput = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(item?.name ?? "");
  const [description, setDescription] = useState(item?.description ?? "");
  const [kind, setKind] = useState<ItemKind>(item?.kind ?? "equipment");
  const [location, setLocation] = useState(item?.location ?? "");
  const [unit, setUnit] = useState(item?.unit ?? "pièce");
  const [quantity, setQuantity] = useState(String(item?.quantity ?? 0));
  const [low, setLow] = useState(
    item?.low_stock_threshold != null ? String(item.low_stock_threshold) : ""
  );
  const [loanable, setLoanable] = useState(item?.loanable ?? true);
  const [responsible, setResponsible] = useState<MemberCard | null>(
    item?.responsible ?? null
  );
  // The current photo, or a picked file shown before it's sent.
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const photo = photoFile
    ? URL.createObjectURL(photoFile)
    : item?.has_photo
      ? itemPhotoUrl(item)
      : null;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    if (!name.trim()) return setError("Le nom est obligatoire.");
    if (!/^\d+$/.test(quantity)) return setError("Quantité invalide.");
    if (low && !/^\d+$/.test(low)) return setError("Seuil invalide.");
    setBusy(true);
    const res = await saveItem(
      {
        name: name.trim(),
        description: description.trim() || null,
        kind,
        location: location.trim() || null,
        unit: unit.trim() || "pièce",
        quantity: Number(quantity),
        low_stock_threshold: low ? Number(low) : null,
        loanable,
        responsible_id: responsible?.id ?? null,
      },
      item?.id
    );
    if (!res.ok) {
      setBusy(false);
      return setError(res.error);
    }
    let saved = res.data;
    if (photoFile) {
      const form = new FormData();
      form.append("file", photoFile);
      const up = await setItemPhoto(saved.id, form);
      if (!up.ok) {
        setBusy(false);
        return setError(`Objet enregistré, mais pas la photo : ${up.error}`);
      }
      saved = up.data;
    }
    setBusy(false);
    onSaved(saved);
  }

  return (
    <>
      <div className="grid gap-4 px-4 pb-4 sm:grid-cols-2">
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.name}>Nom</Label>
          <Input
            id={ids.name}
            value={name}
            maxLength={120}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.desc}>Description</Label>
          <Textarea
            id={ids.desc}
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Type</span>
          <Select
            value={kind}
            onValueChange={(v) => {
              setKind(v as ItemKind);
              setLoanable(v === "equipment");
            }}
          >
            <SelectTrigger aria-label="Type d’objet">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="equipment">Matériel (revient)</SelectItem>
              <SelectItem value="consumable">Consommable</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.loc}>Emplacement</Label>
          <Input
            id={ids.loc}
            value={location}
            onChange={(e) => setLocation(e.target.value)}
          />
        </div>
        {item && (
          <p className="text-xs text-muted-foreground sm:col-span-2">
            Stock : {item.quantity} {item.unit}(s). Pour le changer, utilisez «
            Ajouter » ou « Retirer » dans la fiche de l’objet : chaque
            changement reste dans l’historique.
          </p>
        )}
        {!item && (
          <div className="grid gap-1.5">
            <Label htmlFor={ids.qty}>Stock initial</Label>
            <Input
              id={ids.qty}
              inputMode="numeric"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
            />
          </div>
        )}
        <div className="grid gap-1.5">
          <Label htmlFor={ids.unit}>Unité</Label>
          <Input
            id={ids.unit}
            value={unit}
            onChange={(e) => setUnit(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.low}>
            Alerte stock bas{" "}
            <span className="font-normal text-muted-foreground">
              (facultatif)
            </span>
          </Label>
          <Input
            id={ids.low}
            inputMode="numeric"
            value={low}
            onChange={(e) => setLow(e.target.value)}
          />
        </div>
        <Label className="flex items-center gap-3 sm:col-span-2">
          <Switch checked={loanable} onCheckedChange={setLoanable} />
          Peut être emprunté par les membres
        </Label>
        <div className="grid gap-1.5 sm:col-span-2">
          <span className="text-sm font-medium">
            Responsable{" "}
            <span className="font-normal text-muted-foreground">
              (reçoit les alertes ; sinon tous les gestionnaires)
            </span>
          </span>
          {responsible ? (
            <div className="flex items-center justify-between rounded-md border px-3 py-1.5 text-sm">
              {fullName(responsible)}
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setResponsible(null)}
              >
                Retirer
              </Button>
            </div>
          ) : (
            <MemberSearch onPick={setResponsible} />
          )}
        </div>
        <div className="grid gap-2 sm:col-span-2">
          <span className="text-sm font-medium">Photo</span>
          <div className="flex items-center gap-3">
            {photo ? (
              <div className="relative">
                <UserImage
                  src={photo}
                  alt={name}
                  className="size-20 rounded-md border object-cover"
                />
                {photoFile && (
                  <button
                    type="button"
                    aria-label="Retirer la photo choisie"
                    className="absolute -top-2 -right-2 rounded-full bg-background p-0.5 shadow"
                    onClick={() => setPhotoFile(null)}
                  >
                    <X className="size-3.5" />
                  </button>
                )}
              </div>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => fileInput.current?.click()}
            >
              <ImagePlus /> {photo ? "Changer" : "Ajouter"}
            </Button>
            <input
              ref={fileInput}
              type="file"
              accept="image/png,image/jpeg"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (!f) return;
                // A larger photo is compressed in the browser rather than refused.
                void fitImage(f, ITEM_PHOTO_MAX_BYTES).then((fitted) =>
                  fitted
                    ? setPhotoFile(fitted.file)
                    : setError(`${f.name} : photo de plus de 10 Mo.`)
                );
              }}
            />
          </div>
          <p className="text-xs text-muted-foreground">
            Les données de localisation de la photo sont supprimées à l’envoi.
          </p>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive sm:col-span-2">
            {error}
          </p>
        )}
      </div>
      <SheetFooter className="border-t sm:flex-row sm:justify-end">
        <Button variant="outline" onClick={onCancel} disabled={busy}>
          Annuler
        </Button>
        <Button onClick={save} disabled={busy}>
          {busy ? "Enregistrement…" : "Enregistrer"}
        </Button>
      </SheetFooter>
    </>
  );
}

export type StockDirection = "in" | "out";

// The reasons offered each way; a correction goes either way.
const reasonsFor: Record<StockDirection, MovementReason[]> = {
  in: ["purchase", "adjustment"],
  out: ["use", "loss", "adjustment"],
};

/**
 * Add to or take from what is owned (#286): a purchase, a use, a loss or a
 * correction, the only way owned quantity changes after the item is created.
 * `expenseId` links a purchase to the paid F12 expense that bought it (#289).
 */
export function MovementDialog({
  item,
  onOpenChange,
  onSaved,
  direction = "in",
  defaultReason,
  expenseId,
}: {
  item: ItemOut | null;
  onOpenChange: (open: boolean) => void;
  onSaved: (item: ItemOut) => void;
  direction?: StockDirection;
  defaultReason?: MovementReason;
  expenseId?: number;
}) {
  return (
    <Dialog open={item !== null} onOpenChange={onOpenChange}>
      <DialogContent>
        {item && (
          <MovementForm
            key={`${item.id}-${direction}`}
            item={item}
            onSaved={onSaved}
            initialDirection={direction}
            defaultReason={defaultReason}
            expenseId={expenseId}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function MovementForm({
  item,
  onSaved,
  initialDirection,
  defaultReason,
  expenseId,
}: {
  item: ItemOut;
  onSaved: (item: ItemOut) => void;
  initialDirection: StockDirection;
  defaultReason?: MovementReason;
  expenseId?: number;
}) {
  const ids = { qty: useId(), note: useId() };
  // A purchase linked to an expense only adds.
  const fixed = expenseId !== undefined;
  const [direction, setDirection] = useState<StockDirection>(
    fixed ? "in" : initialDirection
  );
  const [reason, setReason] = useState<MovementReason>(
    defaultReason ?? reasonsFor[initialDirection][0]
  );
  const [qty, setQty] = useState("1");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const n = Number(qty);
  const valid = /^\d+$/.test(qty.trim()) && n > 0;

  function turn(to: StockDirection) {
    setDirection(to);
    if (!reasonsFor[to].includes(reason)) setReason(reasonsFor[to][0]);
  }

  async function save() {
    if (!valid) return setError("Quantité invalide.");
    if (direction === "out" && n > item.available)
      return setError(
        `Seules ${item.available} ${item.unit}(s) ne sont ni réservées ni en prêt.`
      );
    setBusy(true);
    const res = await recordMovement(item.id, {
      delta: direction === "in" ? n : -n,
      reason,
      note: note.trim() || null,
      expense_id: expenseId ?? null,
    });
    setBusy(false);
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  const after = valid
    ? item.quantity + (direction === "in" ? n : -n)
    : item.quantity;

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {direction === "in" ? "Ajouter au stock" : "Retirer du stock"}
        </DialogTitle>
        <DialogDescription>
          {item.name} : {item.quantity} {item.unit}(s) possédé(s),{" "}
          {item.available} disponible(s).
          {expenseId && ` Lié à la dépense n°${expenseId}.`}
        </DialogDescription>
      </DialogHeader>
      {!fixed && (
        <div className="grid grid-cols-2 gap-1 rounded-md bg-muted p-1">
          {(["in", "out"] as const).map((d) => (
            <Button
              key={d}
              type="button"
              size="sm"
              variant="ghost"
              className={cn(direction === d && "bg-background shadow-sm")}
              aria-pressed={direction === d}
              onClick={() => turn(d)}
            >
              {d === "in" ? <Plus /> : <Minus />}
              {d === "in" ? "Ajouter" : "Retirer"}
            </Button>
          ))}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <Label htmlFor={ids.qty}>Quantité</Label>
          <Input
            id={ids.qty}
            inputMode="numeric"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Motif</span>
          <Select
            value={reason}
            onValueChange={(v) => setReason(v as MovementReason)}
            disabled={fixed}
          >
            <SelectTrigger aria-label="Motif">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {reasonsFor[direction].map((r) => (
                <SelectItem key={r} value={r}>
                  {reasonLabel[r]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.note}>Note</Label>
          <Textarea
            id={ids.note}
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        Après : {after} {item.unit}(s) possédé(s).
      </p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save} disabled={busy}>
          {busy
            ? "Enregistrement…"
            : direction === "in"
              ? "Ajouter"
              : "Retirer"}
        </Button>
      </DialogFooter>
    </>
  );
}

/** Move free units to another place; `locations` are suggested. */
export function MoveDialog({
  item,
  locations,
  onOpenChange,
  onSaved,
}: {
  item: ItemOut | null;
  locations: string[];
  onOpenChange: (open: boolean) => void;
  onSaved: (item: ItemOut) => void;
}) {
  return (
    <Dialog open={item !== null} onOpenChange={onOpenChange}>
      <DialogContent>
        {item && (
          <MoveForm
            key={item.id}
            item={item}
            locations={locations.filter((l) => l !== item.location)}
            onSaved={onSaved}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function MoveForm({
  item,
  locations,
  onSaved,
}: {
  item: ItemOut;
  locations: string[];
  onSaved: (item: ItemOut) => void;
}) {
  const ids = { qty: useId(), loc: useId(), list: useId() };
  const [qty, setQty] = useState(String(item.available));
  const [location, setLocation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const n = Number(qty);
  const all = n === item.quantity;

  async function save() {
    if (!/^\d+$/.test(qty.trim()) || n < 1 || n > item.available)
      return setError(`Entre 1 et ${item.available}.`);
    if (!location.trim()) return setError("Indiquez la destination.");
    setBusy(true);
    const res = await moveItem(item.id, {
      quantity: n,
      location: location.trim(),
    });
    setBusy(false);
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Déplacer</DialogTitle>
        <DialogDescription>
          {item.name}
          {item.location ? ` à ${item.location}` : ""} : {item.available}{" "}
          {item.unit}(s) disponible(s) sur {item.quantity}. Ce qui est réservé
          ou en prêt reste ici.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <Label htmlFor={ids.qty}>Quantité</Label>
          <Input
            id={ids.qty}
            inputMode="numeric"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.loc}>Vers</Label>
          <Input
            id={ids.loc}
            list={ids.list}
            maxLength={200}
            placeholder="Emplacement"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
          />
          <datalist id={ids.list}>
            {locations.map((l) => (
              <option key={l} value={l} />
            ))}
          </datalist>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        {all
          ? "Tout part : l’objet change simplement d’emplacement."
          : "Le reste reste ici. Les unités déplacées rejoignent l’objet du même nom à destination, ou une copie de celui-ci."}
      </p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save} disabled={busy}>
          {busy ? "Déplacement…" : "Déplacer"}
        </Button>
      </DialogFooter>
    </>
  );
}

/**
 * "Emprunter" (#287): any account requests. Managers may instead record a
 * direct loan for someone, straight to "out" (#288).
 */
export function BorrowDialog({
  item,
  canLendDirectly,
  onOpenChange,
  onSaved,
}: {
  item: ItemOut | null;
  canLendDirectly: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (loan: LoanOut) => void;
}) {
  return (
    <Dialog open={item !== null} onOpenChange={onOpenChange}>
      <DialogContent>
        {item && (
          <BorrowForm
            key={item.id}
            item={item}
            canLendDirectly={canLendDirectly}
            onSaved={onSaved}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function BorrowForm({
  item,
  canLendDirectly,
  onSaved,
}: {
  item: ItemOut;
  canLendDirectly: boolean;
  onSaved: (loan: LoanOut) => void;
}) {
  const ids = { qty: useId(), from: useId(), due: useId() };
  const today = new Date().toISOString().slice(0, 10);
  const [qty, setQty] = useState("1");
  const [from, setFrom] = useState(today);
  const [due, setDue] = useState(today);
  const [direct, setDirect] = useState(false);
  const [borrower, setBorrower] = useState<MemberCard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    if (!/^\d+$/.test(qty) || Number(qty) < 1)
      return setError("Quantité invalide.");
    if (direct && !borrower) return setError("Choisissez l’emprunteur.");
    setBusy(true);
    const res = await requestLoan(item.id, {
      quantity: Number(qty),
      from_date: from,
      due_at: due,
      ...(direct && borrower
        ? { hand_out_now: true, borrower_id: borrower.id }
        : {}),
    });
    setBusy(false);
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Emprunter : {item.name}</DialogTitle>
        <DialogDescription>
          {item.available} {item.unit}(s) disponible(s) aujourd’hui. Un
          gestionnaire valide la demande puis vous remet l’objet.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="grid gap-1.5">
          <Label htmlFor={ids.qty}>Quantité</Label>
          <Input
            id={ids.qty}
            inputMode="numeric"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.from}>Du</Label>
          <Input
            id={ids.from}
            type="date"
            value={from}
            min={today}
            onChange={(e) => setFrom(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.due}>Retour le</Label>
          <Input
            id={ids.due}
            type="date"
            value={due}
            min={from}
            onChange={(e) => setDue(e.target.value)}
          />
        </div>
        {canLendDirectly && (
          <div className="grid gap-2 sm:col-span-3">
            <Label className="flex items-center gap-3">
              <Switch checked={direct} onCheckedChange={setDirect} />
              Prêt direct (remis tout de suite, sans demande)
            </Label>
            {direct &&
              (borrower ? (
                <div className="flex items-center justify-between rounded-md border px-3 py-1.5 text-sm">
                  {fullName(borrower)}
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setBorrower(null)}
                  >
                    Changer
                  </Button>
                </div>
              ) : (
                <MemberSearch placeholder="Emprunteur…" onPick={setBorrower} />
              ))}
          </div>
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save} disabled={busy}>
          {busy
            ? "Envoi…"
            : direct
              ? "Enregistrer le prêt"
              : "Demander l’emprunt"}
        </Button>
      </DialogFooter>
    </>
  );
}
