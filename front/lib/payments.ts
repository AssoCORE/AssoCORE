import type { PaymentKind, PaymentMethod, PaymentStatus } from "@/lib/types";

/** The backend's default `PAYMENT_MIN_CENTS` / `PAYMENT_MAX_CENTS`; it checks them again. */
export const PAYMENT_MIN_CENTS = 100;
export const PAYMENT_MAX_CENTS = 1_000_000;

export const kindLabel: Record<PaymentKind, string> = {
  dues: "Cotisation",
  ticket: "Billet",
  donation: "Don",
  request: "Demande de paiement",
  invoice: "Facture",
};

export const methodLabel: Record<PaymentMethod, string> = {
  stripe: "Carte (Stripe)",
  cash: "Espèces",
  cheque: "Chèque",
  transfer: "Virement",
};

export const statusLabel: Record<PaymentStatus, string> = {
  pending: "En attente",
  succeeded: "Payé",
  failed: "Échoué",
  canceled: "Annulé",
  refunded: "Remboursé",
  partially_refunded: "Remboursé en partie",
};

/** Sends the browser to Stripe Checkout (or to the fake one in development). */
export function goToCheckout(url: string) {
  window.location.assign(url);
}
