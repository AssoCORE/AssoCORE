"use client";

import { format } from "date-fns";
import { FileSpreadsheet, Plus, Settings2 } from "lucide-react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { BudgetCategoriesDialog } from "@/components/custom/budget-categories-dialog";
import {
  DataTable,
  type DataTableColumn,
} from "@/components/custom/data-table";
import {
  ExpenseDetailDialog,
  statusInfo,
  statusLabel,
} from "@/components/custom/expense-detail-dialog";
import { ExpenseSheet } from "@/components/custom/expense-sheet";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  budgetSummary,
  listCategories,
  listExpenses,
} from "@/lib/actions/expenses";
import { fiscalYearLabel, formatCents } from "@/lib/finance";
import { FINANCE_ROLES, fullName, hasRole } from "@/lib/roles";
import type {
  BudgetLine,
  BudgetSummaryOut,
  ExpenseCategoryOut,
  ExpenseKind,
  ExpenseOut,
  ExpenseStatus,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const PAGE = 8;
type Tab = "todo" | "history" | "mine";

/**
 * /budget (#276, #279, #281): submitters plan with the summary and follow
 * "Mes demandes"; finance roles also decide, see income and the balance, and
 * export for the accountant.
 */
export function BudgetView({
  currentYear,
  startMonth,
}: {
  /** The fiscal year today, from `GET /finance/fiscal-year`. */
  currentYear: number;
  startMonth: number;
}) {
  const me = useAuth();
  const finance = hasRole(me, ...FINANCE_ROLES);
  const [fy, setFy] = useState(currentYear);
  const [categories, setCategories] = useState<ExpenseCategoryOut[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<BudgetSummaryOut | null>(null);
  const [scope, setScope] = useState<string>("total");
  const [tab, setTab] = useState<Tab>(finance ? "todo" : "mine");
  const [filters, setFilters] = useState<{
    status?: ExpenseStatus;
    kind?: ExpenseKind;
    category?: number;
  }>({});
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState<{
    items: ExpenseOut[];
    total: number;
  } | null>(null);
  const [version, setVersion] = useState(0);
  const [selected, setSelected] = useState<ExpenseOut | null>(null);
  const [sheet, setSheet] = useState<{ expense?: ExpenseOut } | null>(null);
  const [categoriesOpen, setCategoriesOpen] = useState(false);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    budgetSummary(fy).then((res) => {
      if (!live) return;
      if (res.ok) setSummary(res.data);
      else setError(res.error);
    });
    listCategories().then((res) => live && res.ok && setCategories(res.data));
    return () => {
      live = false;
    };
  }, [fy, version]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the refetch trigger
  useEffect(() => {
    let live = true;
    listExpenses({
      fiscalYear: fy,
      status: tab === "todo" ? "pending" : filters.status,
      kind: filters.kind,
      categoryId: filters.category,
      mine: tab === "mine",
      offset,
      limit: PAGE,
    }).then((res) => {
      if (!live) return;
      if (res.ok) setRows(res.data);
      else {
        setRows({ items: [], total: 0 });
        setError(res.error);
      }
    });
    return () => {
      live = false;
    };
  }, [fy, tab, filters, offset, version]);

  const refresh = () => setVersion((v) => v + 1);
  const line: BudgetLine | undefined =
    scope === "total"
      ? summary?.total
      : summary?.categories.find((c) => String(c.category_id) === scope);

  const columns: DataTableColumn<ExpenseOut>[] = [
    {
      key: "date",
      header: "Date",
      render: (r) => (
        <span className="tabular-nums text-muted-foreground">
          {format(new Date(r.created_at), "dd/MM/yyyy")}
        </span>
      ),
      className: "w-28",
      headerClassName: "w-28",
    },
    {
      key: "title",
      header: "Demande",
      render: (r) => (
        <button
          type="button"
          className="flex flex-col text-left hover:underline"
          onClick={() => setSelected(r)}
        >
          <span className="font-medium">{r.title}</span>
          <span className="text-xs text-muted-foreground">
            {r.kind === "purchase" ? "Achat" : "Note de frais"} ·{" "}
            {r.category_name}
            {tab !== "mine" && r.requester && ` · ${fullName(r.requester)}`}
          </span>
        </button>
      ),
    },
    {
      key: "status",
      header: "Statut",
      render: (r) => (
        <span
          className={cn(
            "rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap",
            statusInfo[r.status].className
          )}
        >
          {statusLabel(r)}
        </span>
      ),
      className: "w-28",
      headerClassName: "w-28",
    },
    {
      key: "amount",
      header: "Montant",
      render: (r) => (
        <span className="font-semibold tabular-nums">
          {formatCents(r.amount_cents)}
        </span>
      ),
      className: "w-28 text-right",
      headerClassName: "w-28 text-right",
    },
  ];

  const tabs: { id: Tab; label: string }[] = finance
    ? [
        { id: "todo", label: "À traiter" },
        { id: "history", label: "Toutes les demandes" },
        { id: "mine", label: "Mes demandes" },
      ]
    : [{ id: "mine", label: "Mes demandes" }];

  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <Card>
        <CardContent className="flex flex-col gap-4 p-4 md:p-6">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-lg font-semibold">Budget</h1>
            <Select
              value={String(fy)}
              onValueChange={(v) => {
                setFy(Number(v));
                setOffset(0);
              }}
            >
              <SelectTrigger className="w-36" aria-label="Exercice">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {[0, 1, 2].map((n) => {
                  const y = currentYear - n;
                  return (
                    <SelectItem key={y} value={String(y)}>
                      {fiscalYearLabel(y, startMonth)}
                    </SelectItem>
                  );
                })}
              </SelectContent>
            </Select>
            <div className="ml-auto flex flex-wrap gap-2">
              {finance && (
                <Button
                  variant="outline"
                  onClick={() => setCategoriesOpen(true)}
                >
                  <Settings2 /> Catégories
                </Button>
              )}
              <Button onClick={() => setSheet({})}>
                <Plus /> Faire une demande
              </Button>
            </div>
          </div>

          {!summary ? (
            <Skeleton className="h-20 w-full" />
          ) : (
            <div className="flex flex-col gap-3">
              <Select value={scope} onValueChange={setScope}>
                <SelectTrigger className="w-48" aria-label="Catégorie affichée">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="total">Toutes catégories</SelectItem>
                  {summary.categories.map((c) => (
                    <SelectItem
                      key={c.category_id}
                      value={String(c.category_id)}
                    >
                      {c.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {line && <BudgetGauge line={line} />}
            </div>
          )}
        </CardContent>
      </Card>

      {finance && summary?.income && (
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-2">
            <CardTitle className="text-base">Recettes et solde</CardTitle>
            <Button variant="outline" size="sm" asChild>
              <a href={`/api/expense/export?fiscal_year=${fy}`} download>
                <FileSpreadsheet /> Export comptable (CSV)
              </a>
            </Button>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_auto]">
            <ul className="grid gap-1 text-sm sm:grid-cols-2">
              {summary.income.map((i) => (
                <li
                  key={i.kind}
                  className="flex justify-between gap-4 border-b py-1 last:border-0"
                >
                  <span className="text-muted-foreground">{i.kind}</span>
                  <span className="tabular-nums">
                    {formatCents(i.amount_cents)}
                  </span>
                </li>
              ))}
            </ul>
            <div className="flex flex-col gap-1 sm:items-end sm:text-right">
              <span className="text-xs text-muted-foreground">
                Recettes − dépenses payées
              </span>
              <span
                className={cn(
                  "text-2xl font-bold tabular-nums",
                  (summary.balance_cents ?? 0) < 0
                    ? "text-destructive"
                    : "text-primary"
                )}
              >
                {formatCents(summary.balance_cents ?? 0)}
              </span>
              <span className="text-xs text-muted-foreground">
                sur {formatCents(summary.income_total_cents ?? 0)} de recettes
              </span>
            </div>
          </CardContent>
        </Card>
      )}

      <Card className="min-h-0 flex-1">
        <CardContent className="flex flex-col gap-3 p-0">
          <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
            <div className="flex gap-1" role="tablist">
              {tabs.map((t) => (
                <Button
                  key={t.id}
                  role="tab"
                  aria-selected={tab === t.id}
                  size="sm"
                  variant={tab === t.id ? "secondary" : "ghost"}
                  onClick={() => {
                    setTab(t.id);
                    setOffset(0);
                  }}
                >
                  {t.label}
                </Button>
              ))}
            </div>
            {tab !== "todo" && (
              <div className="ml-auto flex flex-wrap gap-2">
                <FilterSelect
                  label="Statut"
                  value={filters.status}
                  options={Object.entries(statusInfo).map(([k, v]) => [
                    k,
                    v.label,
                  ])}
                  onChange={(v) => {
                    setFilters((f) => ({
                      ...f,
                      status: v as ExpenseStatus | undefined,
                    }));
                    setOffset(0);
                  }}
                />
                <FilterSelect
                  label="Type"
                  value={filters.kind}
                  options={[
                    ["purchase", "Achat"],
                    ["reimbursement", "Note de frais"],
                  ]}
                  onChange={(v) => {
                    setFilters((f) => ({
                      ...f,
                      kind: v as ExpenseKind | undefined,
                    }));
                    setOffset(0);
                  }}
                />
                <FilterSelect
                  label="Catégorie"
                  value={
                    filters.category ? String(filters.category) : undefined
                  }
                  options={categories.map((c) => [String(c.id), c.name])}
                  onChange={(v) => {
                    setFilters((f) => ({
                      ...f,
                      category: v ? Number(v) : undefined,
                    }));
                    setOffset(0);
                  }}
                />
              </div>
            )}
          </div>
          {!rows ? (
            <Skeleton className="m-4 h-40" />
          ) : (
            <>
              <DataTable
                columns={columns}
                data={rows.items}
                rowKey={(r) => String(r.id)}
                emptyMessage={
                  tab === "todo"
                    ? "Aucune demande à traiter."
                    : "Aucune demande."
                }
              />
              {rows.total > PAGE && (
                <div className="flex items-center justify-between border-t px-4 py-2 text-xs text-muted-foreground">
                  <span>
                    {offset + 1}–{Math.min(offset + PAGE, rows.total)} sur{" "}
                    {rows.total}
                  </span>
                  <div className="flex gap-1">
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={offset === 0}
                      onClick={() => setOffset((o) => Math.max(0, o - PAGE))}
                    >
                      Précédent
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={offset + PAGE >= rows.total}
                      onClick={() => setOffset((o) => o + PAGE)}
                    >
                      Suivant
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      <ExpenseDetailDialog
        expense={selected}
        summary={summary}
        onOpenChange={(v) => !v && setSelected(null)}
        onChanged={(e) => {
          setSelected(e);
          refresh();
        }}
        onEdit={(e) => {
          setSelected(null);
          setSheet({ expense: e });
        }}
      />
      <ExpenseSheet
        categories={categories}
        open={sheet !== null}
        onOpenChange={(v) => !v && setSheet(null)}
        expense={sheet?.expense}
        onSaved={() => {
          setSheet(null);
          setTab(finance && tab === "todo" ? "todo" : "mine");
          refresh();
        }}
      />
      {finance && (
        <BudgetCategoriesDialog
          open={categoriesOpen}
          onOpenChange={setCategoriesOpen}
          fiscalYear={fy}
          onChanged={refresh}
        />
      )}
    </div>
  );
}

function BudgetGauge({ line }: { line: BudgetLine }) {
  const {
    allocated_cents: a,
    committed_cents: c,
    spent_cents: s,
    remaining_cents: r,
  } = line;
  const pct = (n: number) => (a > 0 ? Math.min(100, (n / a) * 100) : 0);
  return (
    <div className="flex flex-col gap-2">
      <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <Figure label="Alloué" value={a} />
        <Figure label="Engagé" value={c} hint="approuvé, pas encore payé" />
        <Figure label="Dépensé" value={s} />
        <Figure label="Restant" value={r} tone={r < 0 ? "danger" : "primary"} />
      </div>
      <div
        className="flex h-2.5 overflow-hidden rounded-full bg-muted"
        aria-hidden
      >
        <div className="bg-primary" style={{ width: `${pct(s)}%` }} />
        <div className="bg-primary/40" style={{ width: `${pct(c)}%` }} />
      </div>
    </div>
  );
}

function Figure({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: number;
  hint?: string;
  tone?: "primary" | "danger";
}) {
  return (
    <div className="flex flex-col">
      <span className="text-xs text-muted-foreground" title={hint}>
        {label}
      </span>
      <span
        className={cn(
          "text-xl font-bold tabular-nums",
          tone === "primary" && "text-primary",
          tone === "danger" && "text-destructive"
        )}
      >
        {formatCents(value)}
      </span>
    </div>
  );
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string | undefined;
  options: string[][];
  onChange: (value: string | undefined) => void;
}) {
  return (
    <Select
      value={value ?? "all"}
      onValueChange={(v) => onChange(v === "all" ? undefined : v)}
    >
      <SelectTrigger size="sm" className="w-36" aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{label} : tous</SelectItem>
        {options.map(([v, l]) => (
          <SelectItem key={v} value={v}>
            {l}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
