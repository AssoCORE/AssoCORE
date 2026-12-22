import type { Metadata } from "next";
import {
  AssociationIdentitySettings,
  TaxReceiptSettingsCard,
} from "@/components/custom/document-settings";
import { FiscalYearSettings } from "@/components/custom/fiscal-year-settings";
import { QuotaSettings } from "@/components/custom/quota-settings";
import { RetentionSettings } from "@/components/custom/retention-settings";
import { apiJson } from "@/lib/api";
import { isStorageKey, quotasOf, retentionRulesOf } from "@/lib/settings";
import type { SettingsOut } from "@/lib/types";

export const metadata: Metadata = { title: "Paramètres" };

// Admin "Paramètres": every section reads and writes `/settings/`.
export default async function SettingsPage() {
  const settings = await apiJson<SettingsOut>("/settings/");
  const rules = retentionRulesOf(settings);
  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <header>
        <h1 className="text-xl font-semibold">Paramètres</h1>
        <p className="text-sm text-muted-foreground">
          Réglages de l’association, réservés aux admins.
        </p>
      </header>
      <AssociationIdentitySettings initial={settings.values} />
      <TaxReceiptSettingsCard initial={settings.values} />
      <FiscalYearSettings
        initialMonth={settings.values.fiscal_year_start_month}
      />
      <RetentionSettings
        initialRules={rules.filter((r) => !isStorageKey(r.key))}
      />
      <RetentionSettings
        title="Stockage"
        description="Espace personnel de chaque rôle, et durée de conservation de la corbeille, des versions et de l’activité de Nextcloud."
        initialRules={rules.filter((r) => isStorageKey(r.key))}
      >
        <QuotaSettings initial={quotasOf(settings)} />
      </RetentionSettings>
    </div>
  );
}
