import type { RetentionRule, SettingsOut } from "@/lib/types";

// French wording for the retention keys of back/app/core/settings.py. A key the
// backend adds without an entry here still shows, with its English description.
const RETENTION: Record<
  string,
  { data: string; from: string; legal?: string }
> = {
  notification_retention_months: {
    data: "Notifications",
    from: "après leur envoi",
  },
  reminder_retention_days: { data: "Rappels", from: "après leur date" },
  event_retention_months: {
    data: "Inscriptions et présences aux évènements (seuls les totaux restent)",
    from: "après l’évènement",
  },
  invitation_retention_days: {
    data: "Invitations expirées ou révoquées",
    from: "après leur fin",
  },
  role_audit_retention_months: {
    data: "Historique des changements de rôle",
    from: "après le changement",
  },
  feed_post_retention_months: {
    data: "Publications du fil, avec commentaires, réactions et images",
    from: "après leur publication",
  },
  poll_vote_retention_days: {
    data: "Votes nominatifs des sondages (les résultats restent)",
    from: "après la clôture",
  },
  message_retention_months: {
    data: "Messages de discussion",
    from: "après leur envoi",
  },
  archived_chat_retention_months: {
    data: "Discussions d’évènement archivées",
    from: "après l’archivage",
  },
  deleted_content_retention_days: {
    data: "Contenu des messages et commentaires supprimés (visible des modérateurs)",
    from: "après la suppression",
  },
  nc_trash_retention_days: {
    data: "Corbeille Nextcloud",
    from: "après la suppression",
  },
  nc_versions_retention_days: {
    data: "Anciennes versions des fichiers",
    from: "après leur remplacement",
  },
  nc_activity_retention_days: {
    data: "Activité Nextcloud (qui a modifié quel fichier)",
    from: "après la modification",
  },
  expense_request_retention_months: {
    data: "Demandes de dépense refusées ou annulées, avec leurs justificatifs",
    from: "après la décision",
  },
  payment_attempt_retention_days: {
    data: "Paiements jamais aboutis",
    from: "après leur début",
  },
  loan_retention_months: {
    data: "Emprunteur d’un prêt de matériel",
    from: "après le retour",
  },
  inventory_movement_author_retention_months: {
    data: "Auteur d’un mouvement de stock (les quantités restent)",
    from: "après le mouvement",
  },
  former_member_retention_months: {
    data: "Compte d’un ancien membre (prévenu 30 jours avant)",
    from: "après sa dernière adhésion",
  },
  payment_request_retention_months: {
    data: "Demandes de paiement closes et membres sollicités",
    from: "après la clôture",
  },
  donation_message_retention_months: {
    data: "Message laissé avec un don",
    from: "après le don",
  },
  accounting_retention_years: {
    data: "Pièces comptables : paiements, dépenses payées et justificatifs",
    from: "après la fin de l’exercice",
    legal: "Code de commerce L123-22, LPF : 10 ans minimum",
  },
  invoice_draft_retention_months: {
    data: "Brouillons de facture jamais émis",
    from: "après leur création",
  },
  billing_contact_retention_months: {
    data: "Contacts de facturation",
    from: "après leur dernière facture",
  },
  newsletter_delivery_retention_months: {
    data: "Destinataires d’une newsletter (les totaux restent)",
    from: "après l’envoi",
  },
};

const UNIT = /_(days|months|years)$/;

/** The retention keys of `GET /settings/`, as rows of the settings page. */
export function retentionRulesOf(s: SettingsOut): RetentionRule[] {
  return Object.entries(s.info)
    .filter(([key, info]) => UNIT.test(key) && !info.read_only)
    .filter(([key]) => key.includes("retention"))
    .map(([key, info]) => {
      const words = RETENTION[key];
      return {
        key,
        data: words?.data ?? info.description,
        from: words?.from ?? "",
        unit: (key.match(UNIT)?.[1] ?? "days") as RetentionRule["unit"],
        value: Number(s.values[key]),
        default: Number(info.default),
        min: Number(info.min ?? 1),
        max: Number(info.max ?? 3650),
        legalBasis: words?.legal,
      };
    });
}

export const isStorageKey = (key: string) => key.startsWith("nc_");

/** `nc_quota_<role>_mb`: personal space per role. */
export function quotasOf(s: SettingsOut): Record<string, number> {
  return Object.fromEntries(
    Object.entries(s.values)
      .filter(([k]) => /^nc_quota_\w+_mb$/.test(k))
      .map(([k, v]) => [k.slice(9, -3), Number(v)])
  );
}
