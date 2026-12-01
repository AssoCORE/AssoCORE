import { mockMember } from "@/lib/mock/directory";
import type {
  ItemCreate,
  ItemKind,
  ItemOut,
  LoanOut,
  LoanStatus,
  MemberCard,
  MovementOut,
  MovementReason,
} from "@/lib/types";

// Stand-in for #283. It applies the story's rules itself: `available` is
// owned − reserved (approved) − out, a movement can't leave less than what is
// promised or lent, and loans go requested → approved → out → returned. Wiring
// F13 means calling /inventory/ and deleting this file.

const daysFromNow = (n: number) =>
  new Date(Date.now() + n * 24 * 60 * 60 * 1000).toISOString();
const wait = (ms = 250) => new Promise((r) => setTimeout(r, ms));
type Result<T> = { ok: true; data: T } | { ok: false; error: string };

type RawItem = Omit<ItemOut, "available">;

const photo = (label: string, hue: number) =>
  `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"><rect width="200" height="200" fill="hsl(${hue},60%,85%)"/><text x="100" y="110" font-family="sans-serif" font-size="18" text-anchor="middle" fill="hsl(${hue},40%,30%)">${label}</text></svg>`
  )}`;

const items: RawItem[] = [
  {
    id: 1,
    name: "Vidéoprojecteur",
    description: "Epson, câble HDMI inclus",
    kind: "equipment",
    location: "Local, armoire A",
    unit: "pièce",
    quantity: 2,
    low_stock_threshold: null,
    loanable: true,
    responsible: mockMember(2),
    photo_url: photo("Projecteur", 200),
    archived: false,
  },
  {
    id: 2,
    name: "Enceinte portable",
    description: null,
    kind: "equipment",
    location: "Local, armoire A",
    unit: "pièce",
    quantity: 1,
    low_stock_threshold: null,
    loanable: true,
    responsible: null,
    photo_url: null,
    archived: false,
  },
  {
    id: 3,
    name: "Gobelets réutilisables",
    description: "Logo de l’asso",
    kind: "consumable",
    location: "Cave",
    unit: "pièce",
    quantity: 140,
    low_stock_threshold: 50,
    loanable: false,
    responsible: mockMember(3),
    photo_url: photo("Gobelets", 30),
    archived: false,
  },
  {
    id: 4,
    name: "Ramettes de papier A4",
    description: null,
    kind: "consumable",
    location: "Bureau",
    unit: "ramette",
    quantity: 3,
    low_stock_threshold: 5,
    loanable: false,
    responsible: null,
    photo_url: null,
    archived: false,
  },
  {
    id: 5,
    name: "Tables pliantes",
    description: "180 × 75 cm",
    kind: "equipment",
    location: "Cave",
    unit: "pièce",
    quantity: 12,
    low_stock_threshold: null,
    loanable: true,
    responsible: null,
    photo_url: photo("Tables", 120),
    archived: false,
  },
];

let nextMovement = 100;
const movements = new Map<number, MovementOut[]>([
  [
    3,
    [
      {
        id: 1,
        delta: 200,
        reason: "purchase",
        note: "Commande initiale",
        user: mockMember(1),
        expense_id: null,
        created_at: daysFromNow(-60),
      },
      {
        id: 2,
        delta: -60,
        reason: "use",
        note: "Forum des associations",
        user: mockMember(3),
        expense_id: null,
        created_at: daysFromNow(-20),
      },
    ],
  ],
  [
    4,
    [
      {
        id: 3,
        delta: -7,
        reason: "use",
        note: null,
        user: mockMember(2),
        expense_id: null,
        created_at: daysFromNow(-3),
      },
    ],
  ],
]);

let nextLoan = 50;
const loans: LoanOut[] = [
  {
    id: 1,
    item: { id: 1, name: "Vidéoprojecteur", unit: "pièce" },
    borrower: mockMember(4),
    quantity: 1,
    status: "requested",
    from_date: daysFromNow(2),
    due_at: daysFromNow(4),
    event: null,
    decision_note: null,
    returned_quantity: null,
    condition_note: null,
    requested_at: daysFromNow(-1),
  },
  {
    id: 2,
    item: { id: 5, name: "Tables pliantes", unit: "pièce" },
    borrower: mockMember(3),
    quantity: 6,
    status: "out",
    from_date: daysFromNow(-5),
    due_at: daysFromNow(-1),
    event: { id: 1, title: "Assemblée générale" },
    decision_note: null,
    returned_quantity: null,
    condition_note: null,
    requested_at: daysFromNow(-8),
  },
  {
    id: 3,
    item: { id: 2, name: "Enceinte portable", unit: "pièce" },
    borrower: mockMember(1),
    quantity: 1,
    status: "approved",
    from_date: daysFromNow(1),
    due_at: daysFromNow(3),
    event: null,
    decision_note: null,
    returned_quantity: null,
    condition_note: null,
    requested_at: daysFromNow(-2),
  },
  {
    id: 4,
    item: { id: 1, name: "Vidéoprojecteur", unit: "pièce" },
    borrower: mockMember(1),
    quantity: 1,
    status: "returned",
    from_date: daysFromNow(-30),
    due_at: daysFromNow(-28),
    event: null,
    decision_note: null,
    returned_quantity: 1,
    condition_note: "RAS",
    requested_at: daysFromNow(-32),
  },
];

const committed = (itemId: number) =>
  loans
    .filter(
      (l) =>
        l.item.id === itemId && (l.status === "approved" || l.status === "out")
    )
    .reduce((s, l) => s + l.quantity, 0);

const withAvailable = (i: RawItem): ItemOut => ({
  ...i,
  available: i.quantity - committed(i.id),
});
export const isLow = (i: ItemOut) =>
  i.low_stock_threshold !== null && i.available <= i.low_stock_threshold;

export async function mockItems(f: {
  q?: string;
  kind?: ItemKind;
  loanable?: boolean;
  lowStock?: boolean;
  archived?: boolean;
}): Promise<ItemOut[]> {
  await wait();
  const q = f.q?.trim().toLowerCase();
  return items
    .filter((i) => i.archived === !!f.archived)
    .map(withAvailable)
    .filter(
      (i) =>
        !q ||
        `${i.name} ${i.description ?? ""} ${i.location ?? ""}`
          .toLowerCase()
          .includes(q)
    )
    .filter((i) => !f.kind || i.kind === f.kind)
    .filter((i) => !f.loanable || i.loanable)
    .filter((i) => !f.lowStock || isLow(i));
}

export async function mockMovements(itemId: number): Promise<MovementOut[]> {
  await wait(150);
  return [...(movements.get(itemId) ?? [])].sort((a, b) =>
    b.created_at.localeCompare(a.created_at)
  );
}

export async function mockSaveItem(
  body: ItemCreate & {
    responsible: MemberCard | null;
    photo_url: string | null;
  },
  id?: number
): Promise<ItemOut> {
  await wait(400);
  const { responsible_id: _drop, ...fields } = body;
  void _drop;
  const existing = id ? items.find((i) => i.id === id) : undefined;
  if (existing) {
    // Owned quantity never changes here: only movements do.
    Object.assign(existing, { ...fields, quantity: existing.quantity });
    return withAvailable(existing);
  }
  const created: RawItem = { ...fields, id: Date.now(), archived: false };
  items.push(created);
  if (created.quantity > 0)
    movements.set(created.id, [
      {
        id: nextMovement++,
        delta: created.quantity,
        reason: "adjustment",
        note: "Stock initial",
        user: null,
        expense_id: null,
        created_at: new Date().toISOString(),
      },
    ]);
  return withAvailable(created);
}

export async function mockArchiveItem(id: number, archived: boolean) {
  await wait();
  const i = items.find((x) => x.id === id);
  if (i) i.archived = archived;
}

/** `POST /inventory/{id}/movement`, under the item lock on the server. */
export async function mockMovement(
  itemId: number,
  by: MemberCard,
  m: {
    delta: number;
    reason: MovementReason;
    note: string | null;
    expense_id?: number | null;
  }
): Promise<Result<ItemOut>> {
  await wait(300);
  const i = items.find((x) => x.id === itemId);
  if (!i) return { ok: false, error: "Objet introuvable." };
  if (m.delta === 0)
    return { ok: false, error: "La quantité ne peut pas être nulle." };
  if (i.quantity + m.delta < committed(itemId))
    return {
      ok: false,
      error: `Impossible : ${committed(itemId)} ${i.unit}(s) sont réservés ou prêtés.`,
    };
  i.quantity += m.delta;
  movements.set(itemId, [
    ...(movements.get(itemId) ?? []),
    {
      id: nextMovement++,
      delta: m.delta,
      reason: m.reason,
      note: m.note,
      user: by,
      expense_id: m.expense_id ?? null,
      created_at: new Date().toISOString(),
    },
  ]);
  return { ok: true, data: withAvailable(i) };
}

export async function mockLoans(f: {
  mine?: number;
  status?: LoanStatus | "open";
  overdue?: boolean;
}): Promise<LoanOut[]> {
  await wait();
  const now = new Date().toISOString();
  return loans
    .filter((l) => f.mine === undefined || l.borrower?.id === f.mine)
    .filter(
      (l) =>
        !f.status ||
        (f.status === "open"
          ? ["requested", "approved", "out"].includes(l.status)
          : l.status === f.status)
    )
    .filter((l) => !f.overdue || (l.status === "out" && l.due_at < now))
    .sort((a, b) => b.requested_at.localeCompare(a.requested_at))
    .map((l) => ({ ...l }));
}

/** `POST /inventory/{id}/loan` (any account), or a manager's direct loan straight to `out`. */
export async function mockRequestLoan(
  itemId: number,
  borrower: MemberCard,
  body: { quantity: number; from_date: string; due_at: string },
  direct = false
): Promise<Result<LoanOut>> {
  await wait(400);
  const i = items.find((x) => x.id === itemId);
  if (!i?.loanable) return { ok: false, error: "Cet objet ne se prête pas." };
  if (body.quantity < 1) return { ok: false, error: "Quantité invalide." };
  if (body.due_at < body.from_date)
    return { ok: false, error: "Le retour doit être après le début." };
  if (direct && body.quantity > withAvailable(i).available)
    return { ok: false, error: "Pas assez de disponibilité." };
  const loan: LoanOut = {
    id: nextLoan++,
    item: { id: i.id, name: i.name, unit: i.unit },
    borrower,
    quantity: body.quantity,
    status: direct ? "out" : "requested",
    from_date: body.from_date,
    due_at: body.due_at,
    event: null,
    decision_note: null,
    returned_quantity: null,
    condition_note: null,
    requested_at: new Date().toISOString(),
  };
  loans.push(loan);
  return { ok: true, data: { ...loan } };
}

type LoanAction =
  | { action: "approve" }
  | { action: "reject"; note: string }
  | { action: "handout" }
  | { action: "return"; returned: number; condition: string | null }
  | { action: "cancel" };

export async function mockLoanAction(
  id: number,
  by: MemberCard,
  a: LoanAction
): Promise<Result<LoanOut>> {
  await wait(350);
  const l = loans.find((x) => x.id === id);
  if (!l) return { ok: false, error: "Prêt introuvable." };
  const item = items.find((i) => i.id === l.item.id);
  switch (a.action) {
    case "approve":
      if (l.status !== "requested")
        return { ok: false, error: "Demande déjà traitée." };
      if (item && l.quantity > withAvailable(item).available)
        return {
          ok: false,
          error: "Pas assez de disponibilité sur ces dates.",
        };
      l.status = "approved";
      break;
    case "reject":
      if (l.status !== "requested")
        return { ok: false, error: "Demande déjà traitée." };
      Object.assign(l, { status: "rejected", decision_note: a.note });
      break;
    case "handout":
      if (l.status !== "approved")
        return { ok: false, error: "Le prêt doit être approuvé." };
      l.status = "out";
      break;
    case "return": {
      if (l.status !== "out")
        return { ok: false, error: "Ce prêt n’est pas en cours." };
      const missing = l.quantity - a.returned;
      if (a.returned < 0 || missing < 0)
        return { ok: false, error: "Quantité rendue invalide." };
      Object.assign(l, {
        status: missing > 0 ? "lost" : "returned",
        returned_quantity: a.returned,
        condition_note: a.condition,
      });
      // A partial return records the missing quantity as a loss.
      if (missing > 0 && item) {
        l.status = "lost";
        item.quantity -= missing;
        movements.set(item.id, [
          ...(movements.get(item.id) ?? []),
          {
            id: nextMovement++,
            delta: -missing,
            reason: "loss",
            note: `Perdu lors du prêt n°${l.id}`,
            user: by,
            expense_id: null,
            created_at: new Date().toISOString(),
          },
        ]);
      }
      break;
    }
    case "cancel":
      if (l.status !== "requested" && l.status !== "approved")
        return { ok: false, error: "Ce prêt ne peut plus être annulé." };
      l.status = "canceled";
      break;
  }
  return { ok: true, data: { ...l } };
}

export const mockActiveItems = () =>
  items.filter((i) => !i.archived).map(withAvailable);
