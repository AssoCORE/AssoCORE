"use client";

import { format } from "date-fns";
import {
  Ban,
  Check,
  Copy,
  FilePlus,
  Link2,
  Pencil,
  Plus,
  Send,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useState } from "react";

import {
  DocumentDialog,
  documentState,
} from "@/components/custom/document-view";
import { eurosToCents } from "@/components/custom/expense-sheet";
import { NotWired } from "@/components/custom/not-wired";
import { SearchBar } from "@/components/custom/search-bar";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { formatCents } from "@/lib/finance";
import {
  docTypeLabel,
  mockCancel,
  mockContacts,
  mockDeleteContact,
  mockDeleteDraft,
  mockDocument,
  mockDocuments,
  mockInvoicePaymentLink,
  mockIssue,
  mockMarkPaid,
  mockSaveContact,
  mockSaveDraft,
} from "@/lib/mock/documents";
import type {
  BillingContactOut,
  DocumentLine,
  DocumentOut,
  DocumentStatus,
  DocumentType,
} from "@/lib/types";
import { cn } from "@/lib/utils";

type Tab = "documents" | "invoices" | "contacts";

/** /documents for finance roles (#318, #319, #320). */
export function DocumentsAdmin() {
  const [tab, setTab] = useState<Tab>("documents");
  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <header className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">Documents</h1>
        <NotWired issue={316} />
        <div className="ml-auto flex gap-1" role="tablist">
          {(
            [
              ["documents", "Tous les documents"],
              ["invoices", "Factures"],
              ["contacts", "Contacts"],
            ] as const
          ).map(([id, label]) => (
            <Button
              key={id}
              role="tab"
              aria-selected={tab === id}
              size="sm"
              variant={tab === id ? "secondary" : "ghost"}
              onClick={() => setTab(id)}
            >
              {label}
            </Button>
          ))}
        </div>
      </header>
      {tab === "contacts" ? (
        <ContactsAdmin />
      ) : (
        <DocumentsList invoicesOnly={tab === "invoices"} />
      )}
    </div>
  );
}

function DocumentsList({ invoicesOnly }: { invoicesOnly: boolean }) {
  const [q, setQ] = useState("");
  const [type, setType] = useState<DocumentType | "all">("all");
  const [status, setStatus] = useState<DocumentStatus | "all">("all");
  const [docs, setDocs] = useState<DocumentOut[] | null>(null);
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState<DocumentOut | null>(null);
  const [editing, setEditing] = useState<{ doc?: DocumentOut } | null>(null);
  const [confirm, setConfirm] = useState<{
    doc: DocumentOut;
    action: "issue" | "cancel";
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [link, setLink] = useState<string | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    mockDocuments({
      q,
      type: invoicesOnly ? "invoice" : type === "all" ? undefined : type,
      status: status === "all" ? undefined : status,
    }).then((d) => live && setDocs(d));
    return () => {
      live = false;
    };
  }, [q, type, status, invoicesOnly, version]);

  function done(
    res:
      | { ok: true; data: DocumentOut }
      | { ok: false; error: string; missing?: string[] }
  ) {
    setVersion((v) => v + 1);
    if (res.ok) {
      setOpen(res.data);
      setError(null);
      setMissing([]);
    } else {
      setError(res.error);
      setMissing(res.missing ?? []);
    }
  }

  return (
    <Card className="min-h-0 flex-1">
      <CardContent className="flex flex-col gap-3 p-4 md:p-6">
        <div className="flex flex-wrap items-center gap-2">
          <SearchBar
            className="min-w-48 flex-1"
            value={q}
            onChange={setQ}
            placeholder="Numéro ou destinataire…"
          />
          {!invoicesOnly && (
            <Select
              value={type}
              onValueChange={(v) => setType(v as DocumentType | "all")}
            >
              <SelectTrigger size="sm" className="w-36" aria-label="Type">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">Tous types</SelectItem>
                {Object.entries(docTypeLabel).map(([k, l]) => (
                  <SelectItem key={k} value={k}>
                    {l}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          <Select
            value={status}
            onValueChange={(v) => setStatus(v as DocumentStatus | "all")}
          >
            <SelectTrigger size="sm" className="w-36" aria-label="Statut">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Tous statuts</SelectItem>
              <SelectItem value="draft">Brouillon</SelectItem>
              <SelectItem value="issued">Émis</SelectItem>
              <SelectItem value="paid">Payé</SelectItem>
              <SelectItem value="canceled">Annulé</SelectItem>
            </SelectContent>
          </Select>
          {invoicesOnly && (
            <Button size="sm" onClick={() => setEditing({})}>
              <FilePlus /> Nouvelle facture
            </Button>
          )}
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive"
          >
            {error}
            {missing.length > 0 && (
              <>
                {" "}
                À compléter : {missing.join(", ")}.{" "}
                <Link
                  href="/settings#identity"
                  className="underline underline-offset-2"
                >
                  Paramètres
                </Link>
              </>
            )}
          </div>
        )}

        {docs === null ? (
          <Skeleton className="h-40" />
        ) : docs.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            Aucun document.
          </p>
        ) : (
          <ul className="divide-y">
            {docs.map((d) => {
              const state = documentState(d);
              return (
                <li
                  key={d.id}
                  className="flex flex-col gap-1 py-2 sm:flex-row sm:items-center sm:gap-3"
                >
                  <button
                    type="button"
                    className="flex min-w-0 flex-1 flex-col text-left"
                    onClick={() => setOpen(d)}
                  >
                    <span className="font-medium hover:underline">
                      {docTypeLabel[d.type]} {d.number ?? "(brouillon)"}
                    </span>
                    <span className="truncate text-xs text-muted-foreground">
                      {d.recipient_name}
                      {d.issued_at &&
                        ` · ${format(new Date(d.issued_at), "dd/MM/yyyy")}`}
                      {d.references && ` · corrige ${d.references.number}`}
                      {d.credit_notes.length > 0 &&
                        ` · avoir(s) ${d.credit_notes.map((c) => c.number).join(", ")}`}
                    </span>
                  </button>
                  <span
                    className={cn(
                      "w-fit rounded-full px-2 py-0.5 text-xs font-medium",
                      state.className
                    )}
                  >
                    {state.label}
                  </span>
                  <span className="w-24 text-right font-semibold tabular-nums">
                    {formatCents(d.total_cents)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </CardContent>

      <DocumentDialog
        doc={open}
        onOpenChange={(v) => !v && setOpen(null)}
        onOpen={(id) => setOpen(mockDocument(id))}
      >
        {open?.type === "invoice" && open.status === "draft" && (
          <>
            <Button
              variant="ghost"
              onClick={async () => {
                await mockDeleteDraft(open.id);
                setOpen(null);
                setVersion((v) => v + 1);
              }}
            >
              <Trash2 /> Supprimer le brouillon
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setEditing({ doc: open });
                setOpen(null);
              }}
            >
              <Pencil /> Modifier
            </Button>
            <Button onClick={() => setConfirm({ doc: open, action: "issue" })}>
              <Send /> Émettre
            </Button>
          </>
        )}
        {open?.type === "invoice" && open.status === "issued" && (
          <>
            <Button
              variant="ghost"
              onClick={() => setConfirm({ doc: open, action: "cancel" })}
            >
              <Ban /> Annuler
            </Button>
            <Button
              variant="outline"
              onClick={async () => {
                const url = await mockInvoicePaymentLink(open.id);
                if (url) setLink(`${window.location.origin}${url}`);
              }}
            >
              <Link2 /> Lien de paiement
            </Button>
            <Button onClick={async () => done(await mockMarkPaid(open.id))}>
              <Check /> Marquer payée
            </Button>
          </>
        )}
      </DocumentDialog>

      <AlertDialog
        open={confirm !== null}
        onOpenChange={(v) => !v && setConfirm(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirm?.action === "issue"
                ? "Émettre la facture ?"
                : "Annuler la facture ?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirm?.action === "issue"
                ? "C’est définitif : elle reçoit son numéro, ne pourra plus être modifiée ni supprimée, et part par email au destinataire."
                : `Un avoir de ${confirm ? formatCents(confirm.doc.total_cents - confirm.doc.credited_cents) : ""} est émis. La facture et son numéro restent, marqués annulés.`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Revenir</AlertDialogCancel>
            <AlertDialogAction
              onClick={async () => {
                if (!confirm) return;
                const { doc, action } = confirm;
                setConfirm(null);
                setOpen(null);
                done(
                  action === "issue"
                    ? await mockIssue(doc.id)
                    : await mockCancel(doc.id)
                );
              }}
            >
              {confirm?.action === "issue"
                ? "Émettre définitivement"
                : "Annuler et émettre l’avoir"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Dialog open={link !== null} onOpenChange={(v) => !v && setLink(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Lien de paiement</DialogTitle>
            <DialogDescription>
              Une fois payé par carte, la facture passe à « payée ».
            </DialogDescription>
          </DialogHeader>
          <div className="flex gap-2">
            <Input readOnly value={link ?? ""} aria-label="Lien de paiement" />
            <Button
              variant="outline"
              size="icon"
              aria-label="Copier"
              onClick={() => link && navigator.clipboard.writeText(link)}
            >
              <Copy />
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog
        open={editing !== null}
        onOpenChange={(v) => !v && setEditing(null)}
      >
        <DialogContent className="sm:max-w-2xl">
          {editing && (
            <InvoiceEditor
              doc={editing.doc}
              onSaved={(d) => {
                setEditing(null);
                setVersion((v) => v + 1);
                setOpen(d);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

/** Draft invoice: contact, lines with totals, due date (#320). */
function InvoiceEditor({
  doc,
  onSaved,
}: {
  doc?: DocumentOut;
  onSaved: (d: DocumentOut) => void;
}) {
  const dueId = useId();
  const contacts = mockContacts();
  const [contactId, setContactId] = useState(
    String(doc?.contact_id ?? contacts[0]?.id ?? "")
  );
  const [lines, setLines] = useState<
    { label: string; quantity: string; unit: string }[]
  >(
    doc?.lines.map((l) => ({
      label: l.label,
      quantity: String(l.quantity),
      unit: (l.unit_cents / 100).toFixed(2).replace(".", ","),
    })) ?? [{ label: "", quantity: "1", unit: "" }]
  );
  const [due, setDue] = useState(
    () =>
      doc?.due_at?.slice(0, 10) ??
      new Date(Date.now() + 30 * 864e5).toISOString().slice(0, 10)
  );
  const [error, setError] = useState<string | null>(null);

  const parsed: (DocumentLine | null)[] = lines.map((l) => {
    const unit = eurosToCents(l.unit);
    const qty = Number(l.quantity);
    return l.label.trim() && unit !== null && Number.isInteger(qty) && qty > 0
      ? { label: l.label.trim(), quantity: qty, unit_cents: unit }
      : null;
  });
  const totalCents = parsed.reduce(
    (s, l) => s + (l ? l.quantity * l.unit_cents : 0),
    0
  );

  async function save() {
    const contact = contacts.find((c) => String(c.id) === contactId);
    if (!contact)
      return setError("Choisissez un destinataire (onglet Contacts).");
    if (parsed.some((l) => l === null))
      return setError(
        "Chaque ligne a besoin d’un libellé, d’une quantité et d’un prix."
      );
    const res = await mockSaveDraft({
      id: doc?.id,
      contact,
      lines: parsed as DocumentLine[],
      due_at: due ? new Date(due).toISOString() : null,
    });
    if (res.ok) onSaved(res.data);
    else setError(res.error);
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {doc ? "Modifier le brouillon" : "Nouvelle facture"}
        </DialogTitle>
        <DialogDescription>
          Un brouillon n’a pas de numéro : il en reçoit un à l’émission.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Destinataire</span>
          <Select value={contactId} onValueChange={setContactId}>
            <SelectTrigger aria-label="Destinataire">
              <SelectValue placeholder="Choisir un contact" />
            </SelectTrigger>
            <SelectContent>
              {contacts.map((c) => (
                <SelectItem key={c.id} value={String(c.id)}>
                  {c.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={dueId}>Échéance</Label>
          <Input
            id={dueId}
            type="date"
            value={due}
            onChange={(e) => setDue(e.target.value)}
          />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <div className="grid grid-cols-[minmax(0,1fr)_4rem_6rem_6rem_2rem] gap-2 text-xs text-muted-foreground">
          <span>Désignation</span>
          <span className="text-right">Qté</span>
          <span className="text-right">Prix (€)</span>
          <span className="text-right">Total</span>
        </div>
        {lines.map((l, i) => (
          <div
            // biome-ignore lint/suspicious/noArrayIndexKey: lines are edited in place by position
            key={i}
            className="grid grid-cols-[minmax(0,1fr)_4rem_6rem_6rem_2rem] items-center gap-2"
          >
            <Input
              aria-label={`Désignation ligne ${i + 1}`}
              value={l.label}
              onChange={(e) =>
                setLines((c) =>
                  c.map((x, j) =>
                    j === i ? { ...x, label: e.target.value } : x
                  )
                )
              }
            />
            <Input
              aria-label={`Quantité ligne ${i + 1}`}
              inputMode="numeric"
              className="text-right"
              value={l.quantity}
              onChange={(e) =>
                setLines((c) =>
                  c.map((x, j) =>
                    j === i ? { ...x, quantity: e.target.value } : x
                  )
                )
              }
            />
            <Input
              aria-label={`Prix ligne ${i + 1}`}
              inputMode="decimal"
              className="text-right"
              value={l.unit}
              onChange={(e) =>
                setLines((c) =>
                  c.map((x, j) =>
                    j === i ? { ...x, unit: e.target.value } : x
                  )
                )
              }
            />
            <span className="text-right text-sm tabular-nums">
              {parsed[i]
                ? formatCents(parsed[i].quantity * parsed[i].unit_cents)
                : "—"}
            </span>
            <Button
              variant="ghost"
              size="icon"
              className="size-8"
              aria-label={`Retirer la ligne ${i + 1}`}
              disabled={lines.length === 1}
              onClick={() => setLines((c) => c.filter((_, j) => j !== i))}
            >
              <X />
            </Button>
          </div>
        ))}
        <div className="flex items-center justify-between">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              setLines((c) => [...c, { label: "", quantity: "1", unit: "" }])
            }
          >
            <Plus /> Ligne
          </Button>
          <span className="text-lg font-bold tabular-nums">
            Total : {formatCents(totalCents)}
          </span>
        </div>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save}>Enregistrer le brouillon</Button>
      </DialogFooter>
    </>
  );
}

/** Third-party recipients (#319). */
function ContactsAdmin() {
  const [contacts, setContacts] = useState(mockContacts);
  const [editing, setEditing] = useState<BillingContactOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 p-4 md:p-6">
        <div className="flex items-center gap-2">
          <p className="flex-1 text-sm text-muted-foreground">
            Sponsors, partenaires et clients qui reçoivent des factures.
          </p>
          <Button
            size="sm"
            onClick={() =>
              setEditing({
                id: 0,
                name: "",
                address: "",
                email: null,
                siret: null,
                vat_number: null,
                notes: null,
              })
            }
          >
            <Plus /> Nouveau contact
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <ul className="divide-y">
          {contacts.map((c) => (
            <li key={c.id} className="flex items-center gap-3 py-2">
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="font-medium">{c.name}</span>
                <span className="truncate text-xs text-muted-foreground">
                  {c.address}
                  {c.siret && ` · SIRET ${c.siret}`}
                  {c.email && ` · ${c.email}`}
                </span>
              </div>
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Modifier ${c.name}`}
                onClick={() => setEditing(c)}
              >
                <Pencil />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                className="text-destructive hover:text-destructive"
                aria-label={`Supprimer ${c.name}`}
                onClick={async () => {
                  const res = await mockDeleteContact(c.id);
                  if (!res.ok) return setError(res.error);
                  setError(null);
                  setContacts((cur) => cur.filter((x) => x.id !== c.id));
                }}
              >
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
      <Dialog
        open={editing !== null}
        onOpenChange={(v) => !v && setEditing(null)}
      >
        <DialogContent>
          {editing && (
            <ContactForm
              key={editing.id}
              contact={editing}
              onSaved={(saved) => {
                setContacts((cur) =>
                  cur.some((x) => x.id === saved.id)
                    ? cur.map((x) => (x.id === saved.id ? saved : x))
                    : [...cur, saved]
                );
                setEditing(null);
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function ContactForm({
  contact,
  onSaved,
}: {
  contact: BillingContactOut;
  onSaved: (c: BillingContactOut) => void;
}) {
  const ids = {
    name: useId(),
    addr: useId(),
    email: useId(),
    siret: useId(),
    vat: useId(),
    notes: useId(),
  };
  const [c, setC] = useState(contact);
  const [error, setError] = useState<string | null>(null);
  const field =
    (k: keyof BillingContactOut) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setC({ ...c, [k]: e.target.value || null });

  async function save() {
    if (!c.name?.trim() || !c.address?.trim())
      return setError("Nom et adresse sont obligatoires sur une facture.");
    if (c.siret && !/^\d{14}$/.test(c.siret.replace(/\s/g, "")))
      return setError("Un SIRET compte 14 chiffres.");
    onSaved(await mockSaveContact(c));
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {contact.id ? "Modifier le contact" : "Nouveau contact"}
        </DialogTitle>
        <DialogDescription>
          Ces informations sont recopiées sur chaque facture émise.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.name}>Nom</Label>
          <Input id={ids.name} value={c.name} onChange={field("name")} />
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.addr}>Adresse</Label>
          <Textarea
            id={ids.addr}
            rows={2}
            value={c.address}
            onChange={field("address")}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.email}>Email</Label>
          <Input
            id={ids.email}
            type="email"
            value={c.email ?? ""}
            onChange={field("email")}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.siret}>SIRET</Label>
          <Input
            id={ids.siret}
            value={c.siret ?? ""}
            onChange={field("siret")}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.vat}>N° TVA intracom.</Label>
          <Input
            id={ids.vat}
            value={c.vat_number ?? ""}
            onChange={field("vat_number")}
          />
        </div>
        <div className="grid gap-1.5 sm:col-span-2">
          <Label htmlFor={ids.notes}>Notes</Label>
          <Textarea
            id={ids.notes}
            rows={2}
            value={c.notes ?? ""}
            onChange={field("notes")}
          />
        </div>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button onClick={save}>Enregistrer</Button>
      </DialogFooter>
    </>
  );
}
