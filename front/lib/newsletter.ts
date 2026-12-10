// Limits from #261's settings: the server re-encodes each image, then refuses
// (422) to schedule or send a mail over the total.
export const NEWSLETTER_IMAGE_MAX_BYTES = 1024 * 1024;
export const NEWSLETTER_MAX_EMAIL_BYTES = 5 * 1024 * 1024;

/** The editor writes `![alt](asset:12)`; sending turns it into a `cid:` part. */
export const ASSET_PREFIX = "asset:";
