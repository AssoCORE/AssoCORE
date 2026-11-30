import { RetentionSettings } from "@/components/custom/retention-settings";
import { retentionRules } from "@/lib/mock/retention";

// Admin "Paramètres". Each later story adds its own section here: the fiscal
// year (#272), storage (#258), the association's legal identity (#321)…
export default function SettingsPage() {
  return (
    <div className="flex flex-1 flex-col gap-4 md:gap-6">
      <header>
        <h1 className="text-xl font-semibold">Paramètres</h1>
        <p className="text-sm text-muted-foreground">
          Réglages de l’association, réservés aux admins.
        </p>
      </header>
      <RetentionSettings initialRules={retentionRules} />
    </div>
  );
}
