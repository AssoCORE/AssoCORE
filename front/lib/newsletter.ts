// Versioned consent wording (art. 7(1)): the backend logs `wording_version` with
// each opt-in, so the proof shows exactly what the person agreed to. Mirrors
// `NEWSLETTER_CONSENT_WORDING` in the backend (#260): change both together,
// and add a version rather than editing one.
export const NEWSLETTER_CONSENT_VERSION = 1;

export const NEWSLETTER_CONSENT_WORDING: Record<number, string> = {
  1: "Je souhaite recevoir la newsletter de l’association par email. Je peux me désabonner à tout moment, depuis mon profil ou le lien présent dans chaque envoi.",
};

// Limits from #261's settings: the server re-encodes each image, then refuses
// (422) to schedule or send a mail over the total.
export const NEWSLETTER_IMAGE_MAX_BYTES = 1024 * 1024;
export const NEWSLETTER_MAX_EMAIL_BYTES = 5 * 1024 * 1024;

/** The editor writes `![alt](asset:12)`; sending turns it into a `cid:` part. */
export const ASSET_PREFIX = "asset:";
