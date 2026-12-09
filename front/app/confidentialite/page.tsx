import { ChevronLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { apiJson } from "@/lib/api";
import { formatDuration } from "@/lib/format";
import { retentionRulesOf } from "@/lib/settings";
import type { SettingsOut } from "@/lib/types";

export const metadata: Metadata = {
  title: "Politique de confidentialité",
};

// Public (proxy.ts lets it through): a member must be able to read it before
// accepting an invitation. The processing list mirrors the register (#200); the
// retention periods are the association's settings, which `GET /settings/`
// gives to any signed-in member.
const processings = [
  {
    purpose: "Gérer les comptes et l'adhésion",
    basis: "Exécution du contrat d'adhésion (art. 6.1.b)",
    data: "Nom, prénom, nom d'utilisateur, email, téléphone et date de naissance (facultatifs), rôles",
  },
  {
    purpose: "Organiser les évènements",
    basis: "Exécution du contrat d'adhésion (art. 6.1.b)",
    data: "Inscriptions, présences, rôle de staff",
  },
  {
    purpose: "Stocker et partager des fichiers",
    basis: "Exécution du contrat d'adhésion (art. 6.1.b)",
    data: "Fichiers déposés, compte Nextcloud associé",
  },
  {
    purpose: "Communiquer avec les membres (fil, messages, sondages)",
    basis: "Intérêt légitime de l'association (art. 6.1.f)",
    data: "Publications, messages, réactions, votes",
  },
  {
    purpose: "Envoyer la newsletter",
    basis: "Consentement (art. 6.1.a), retirable à tout moment",
    data: "Email, date et preuve du consentement",
  },
  {
    purpose:
      "Encaisser les cotisations, billets et dons ; tenir la comptabilité",
    basis: "Obligation légale (art. 6.1.c) et exécution du contrat",
    data: "Montants, dates, références de paiement (jamais vos numéros de carte)",
  },
  {
    purpose: "Sécuriser la plateforme",
    basis: "Intérêt légitime (art. 6.1.f)",
    data: "Adresse IP (limitation de débit), journaux techniques sans donnée personnelle",
  },
];

const recipients = [
  {
    name: "Nextcloud (hébergé par l'association)",
    role: "Stockage des fichiers",
  },
  {
    name: "Relais SMTP d'EPITECH",
    role: "Envoi des emails (réinitialisation, reçus, newsletter)",
  },
  {
    name: "Stripe",
    role: "Paiements en ligne : reçoit uniquement ce qu'un paiement exige",
  },
];

const rights = [
  [
    "Accès et portabilité",
    "« Télécharger mes données » dans votre profil fournit tout ce que nous détenons sur vous, en JSON.",
  ],
  ["Rectification", "Modifiez vos informations depuis votre profil."],
  [
    "Effacement",
    "« Supprimer mon compte » dans votre profil efface vos données, sauf celles que la loi nous oblige à garder.",
  ],
  [
    "Opposition et retrait du consentement",
    "Désabonnez-vous de la newsletter depuis votre profil ou le lien présent dans chaque envoi.",
  ],
  [
    "Réclamation",
    "Vous pouvez saisir la CNIL (cnil.fr) si vous estimez vos droits non respectés.",
  ],
] as const;

export default async function PrivacyPolicyPage() {
  const settings = await apiJson<SettingsOut>("/settings/").catch(() => null);
  const retentionRules = settings ? retentionRulesOf(settings) : null;
  return (
    <main className="mx-auto flex max-w-3xl flex-col gap-8 px-4 py-10 text-sm leading-relaxed">
      <Link
        href="/"
        className="inline-flex w-fit items-center gap-1 text-muted-foreground hover:text-foreground"
      >
        <ChevronLeft className="size-4" />
        Retour
      </Link>

      <header className="flex flex-col gap-2">
        <h1 className="text-2xl font-semibold">Politique de confidentialité</h1>
        <p className="text-muted-foreground">
          L’association qui exploite cette instance d’AssoCORE est responsable
          du traitement de vos données. Elle ne les vend pas, ne les utilise pas
          à des fins publicitaires et n’emploie aucun outil de mesure
          d’audience.
        </p>
      </header>

      <Section title="Ce que nous traitons, et pourquoi">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead className="text-xs text-muted-foreground">
              <tr className="border-b">
                <th className="py-2 pr-4 font-medium">Finalité</th>
                <th className="py-2 pr-4 font-medium">Base légale</th>
                <th className="py-2 font-medium">Données</th>
              </tr>
            </thead>
            <tbody>
              {processings.map((p) => (
                <tr key={p.purpose} className="border-b align-top">
                  <td className="py-2 pr-4 font-medium">{p.purpose}</td>
                  <td className="py-2 pr-4">{p.basis}</td>
                  <td className="py-2 text-muted-foreground">{p.data}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="Combien de temps nous les gardons">
        <p className="text-muted-foreground">
          Chaque durée est fixée par l’association, dans les limites légales.
          Passé ce délai, les données sont supprimées automatiquement.
        </p>
        {retentionRules === null ? (
          <p className="rounded-lg border px-3 py-2 text-muted-foreground">
            Les durées choisies par l’association s’affichent une fois connecté.
            Le registre des traitements, publié dans la documentation, donne
            leurs valeurs par défaut.
          </p>
        ) : (
          <ul className="divide-y rounded-lg border">
            {retentionRules.map((r) => (
              <li
                key={r.key}
                className="flex flex-col gap-0.5 px-3 py-2 sm:flex-row sm:justify-between sm:gap-4"
              >
                <span>{r.data}</span>
                <span className="shrink-0 text-muted-foreground">
                  {formatDuration(r.value, r.unit)} {r.from}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Qui y a accès">
        <p className="text-muted-foreground">
          Les membres du bureau selon leur rôle, et uniquement les
          sous-traitants ci-dessous, liés par un contrat de sous-traitance (art.
          28). Les autres membres ne voient jamais votre email ni votre
          téléphone.
        </p>
        <ul className="list-disc space-y-1 pl-5">
          {recipients.map((r) => (
            <li key={r.name}>
              <strong>{r.name}</strong> — {r.role}
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Cookies">
        <p className="text-muted-foreground">
          Seuls deux cookies strictement nécessaires sont déposés : ceux de
          votre session de connexion. Aucun cookie de suivi, donc aucun bandeau
          de consentement.
        </p>
      </Section>

      <Section title="Vos droits">
        <dl className="grid gap-3">
          {rights.map(([right, how]) => (
            <div key={right}>
              <dt className="font-medium">{right}</dt>
              <dd className="text-muted-foreground">{how}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </main>
  );
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}
