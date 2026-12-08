import type { Metadata } from "next";
import {
  AssociationIdentitySettings,
  TaxReceiptSettingsCard,
} from "@/components/custom/document-settings";
import { FiscalYearSettings } from "@/components/custom/fiscal-year-settings";
import { QuotaSettings } from "@/components/custom/quota-settings";
import { RetentionSettings } from "@/components/custom/retention-settings";
import { DEFAULT_FISCAL_YEAR_START_MONTH } from "@/lib/finance";
import { retentionRules } from "@/lib/mock/retention";
import { mockRoleQuotas } from "@/lib/mock/storage";

export const metadata: Metadata = { title: "Paramètres" };

const isStorage = (key: string) => key.startsWith("nextcloud_");

// Admin "Paramètres". Each later story adds its own section here.
export default function SettingsPage() {
  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <header>
        <h1 className="text-xl font-semibold">Paramètres</h1>
        <p className="text-sm text-muted-foreground">
          Réglages de l’association, réservés aux admins.
        </p>
      </header>
      <RetentionSettings
        initialRules={retentionRules.filter((r) => !isStorage(r.key))}
      />
      <RetentionSettings
        title="Stockage"
        description="Espace personnel de chaque rôle, et durée de conservation de la corbeille, des versions et de l’activité de Nextcloud."
        issue={250}
        initialRules={retentionRules.filter((r) => isStorage(r.key))}
      >
        <QuotaSettings initial={mockRoleQuotas} />
      </RetentionSettings>
      {/* Mock until #270; F10 (#315) tells whether a document was issued. */}
      <FiscalYearSettings
        initialMonth={DEFAULT_FISCAL_YEAR_START_MONTH}
        documentsIssuedThisYear={false}
      />
      <AssociationIdentitySettings />
      <TaxReceiptSettingsCard />
    </div>
  );
}
