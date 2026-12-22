// Mirrors of back/app/schemas/classes.py — the backend is the source of truth.
// Datetimes arrive as ISO strings without a timezone. User-entered ones (events,
// reminders) are local: `new Date()`. Server-generated ones (notification `date`,
// `linked_at`) are UTC: `parseServerDate()` from lib/format.

export type { Page, Role, UserOut } from "@/lib/auth/types";

export type NotificationOut = {
  id: number;
  date: string;
  message: string;
  from_id: number | null;
  read: boolean;
  /** In-app path the notification opens (#238's notification_links). Optional until it merges. */
  link?: string | null;
};

export type ReminderOut = {
  id: number;
  date: string;
  title: string;
  description: string | null;
};

export type EventOut = {
  id: number;
  title: string;
  description: string | null;
  start_date: string;
  end_date: string;
  /** null: no limit. */
  registrations_limits: number | null;
  creator_id: number | null;
  registered_count: number;
  attended_count: number;
  /** null when there is no limit. */
  spots_left: number | null;
  is_full: boolean;
  /** Changes with each new photo; null without one. */
  photo_version: string | null;
  /** A paid event's ticket price; registering then goes through checkout. */
  price_cents?: number | null;
  /** The caller's own status: nobody sees who else registered or attended. */
  is_registered: boolean;
  is_attending: boolean;
  is_event_staff: boolean;
  /** The event's contacts, visible to every member. */
  staff: MemberCard[];
};

/** `GET /event/{id}/registrants` (a `Page`): the event's organisers only. */
export type RegistrantOut = MemberCard & { checked_in: boolean };

/** `FileNode` from the storage routes (Nextcloud, acting as the current user). */
export type StorageNode = {
  name: string;
  path: string;
  is_dir: boolean;
  size: number;
  mime_type: string;
  last_modified: string;
  etag: string;
  file_id: string;
  /** A Team folder, or a share from someone else. */
  shared?: boolean;
  can_write?: boolean;
};

/** `POST /nextcloud/link/init` — open `login_url`, then poll with `handle`. */
export type NcLinkInit = {
  login_url: string;
  handle: string;
  expires_in: number;
};

export type NcLinkPoll = {
  status: "pending" | "linked";
  nc_username: string | null;
};

export type NcLinkStatus = {
  linked: boolean;
  nc_username: string | null;
  linked_at: string | null;
};

// --- R1 role assignment (#178) ---

/** `PUT /user/{id}/roles` body: the full desired set, `member` always included. */
export type RolesUpdate = { roles: string[] };

/** One row of `GET /user/{id}/role-history` (a `Page`, newest first). */
export type RoleChangeApi = {
  id: number;
  role: { id: number; name: string };
  action: "grant" | "revoke";
  /** A user ID; null for the seed, or once that admin deleted their account. */
  changed_by: number | null;
  created_at: string;
};

/** A role change as the page shows it, with the admin's name resolved. */
export type RoleChangeOut = {
  id: number;
  role: string;
  action: "grant" | "revoke";
  changed_by: { id: number; firstname: string; name: string } | null;
  created_at: string;
};

// --- P4 settings (#199, not merged yet) ---

/** One retention key of the `settings` table, with the bounds the API enforces. */
export type RetentionRule = {
  key: string;
  /** What is kept, in plain words. */
  data: string;
  /** When the clock starts, e.g. "après création". */
  from: string;
  unit: "days" | "months" | "years";
  value: number;
  default: number;
  min: number;
  max: number;
  /** Set when `min` is a legal floor rather than a sanity bound. */
  legalBasis?: string;
};

// --- A2 invitations (back/app/schemas/invitations.py) ---

/** An accepted invitation is deleted at once, so it has no status. */
export type InvitationStatus = "pending" | "expired" | "revoked";

/** One row of `GET /invitation/` (a `Page`): staff and admins. */
export type InvitationOut = {
  id: number;
  email: string;
  /** Extra roles on top of `member`. */
  roles: string[];
  status: InvitationStatus;
  /** Null once the inviter's account is deleted. */
  invited_by: number | null;
  expires_at: string;
  revoked_at: string | null;
  created_at: string;
};

/** `POST /invitation/bulk`: who was invited, and who was skipped and why. */
export type BulkInviteResult = {
  invited: InvitationOut[];
  skipped: {
    email: string;
    reason: "account_exists" | "already_invited" | "duplicate";
  }[];
};

/** `GET /public/invitation/{token}`: just enough to greet the invitee. */
export type PublicInvitationOut = {
  email: string;
  inviter_firstname: string | null;
  expires_at: string;
};

/** `POST /public/invitation/{token}/accept`. */
export type InvitationAccept = {
  username: string;
  firstname: string;
  name: string;
  password: string;
  phone?: string;
  birth_date?: string;
  newsletter_opt_in: boolean;
};

// --- E1 member directory (`GET /directory/`) ---

/** What members may see of each other (art. 25): no email, no phone. */
export type MemberCard = {
  id: number;
  firstname: string;
  name: string;
  username: string;
};

// --- F5 newsletter (back/app/schemas/newsletter*.py) ---

/** `GET /public/newsletter/wording`: the consent text and its version. */
export type ConsentWording = { version: number; text: string };

/** `GET /newsletter/subscription`: the caller's own consent. */
export type NewsletterSubscription = {
  subscribed: boolean;
  /** When the latest opt-in was recorded; null if not subscribed. */
  since: string | null;
  wording: ConsentWording;
};

/** One row of `GET /newsletter/subscribers/?q=` (a `Page`), external only. */
export type NewsletterSubscriberOut = {
  id: number;
  email: string;
  name: string | null;
  status: "pending" | "active";
  created_at: string;
  confirmed_at: string | null;
};

export type NewsletterStatus =
  | "draft"
  | "scheduled"
  | "sending"
  | "sent"
  | "canceled"
  | "failed";

/** Resolved when sending starts, de-duplicated by lower-cased email. */
export type NewsletterAudience = {
  members: boolean;
  event_ids: number[];
  external: boolean;
};

/** `POST /newsletter/{id}/images`: re-encoded, EXIF stripped. */
export type NewsletterImageOut = {
  id: number;
  filename: string;
  content_type: string;
  size: number;
  /** `![](asset:N)`, ready to insert in the body. */
  markdown: string;
};

/** `GET /newsletter/{id}`. Author and sender are user IDs. */
export type NewsletterOut = {
  id: number;
  author_id: number | null;
  subject: string;
  body_md: string;
  audience: NewsletterAudience;
  status: NewsletterStatus;
  scheduled_at: string | null;
  sent_by: number | null;
  started_at: string | null;
  finished_at: string | null;
  recipients_count: number | null;
  sent_count: number | null;
  failed_count: number | null;
  created_at: string;
  updated_at: string | null;
  images: NewsletterImageOut[];
};

/** One row of `GET /newsletter/` (a `Page`). */
export type NewsletterSummary = Pick<
  NewsletterOut,
  | "id"
  | "subject"
  | "status"
  | "scheduled_at"
  | "finished_at"
  | "recipients_count"
  | "created_at"
>;

/** `POST /newsletter/{id}/preview` and `GET /newsletter/{id}/web`. */
export type RenderedNewsletter = { subject: string; html: string };

// --- F9 activity feed (back/app/schemas/feed.py) ---

/** The fixed set, glyph → the key the backend stores and counts by. */
export const REACTIONS = {
  "👍": "thumbs_up",
  "👎": "thumbs_down",
  "❤️": "heart",
  "🎉": "party",
  "😂": "laugh",
  "😮": "wow",
  "😢": "sad",
} as const;
export type ReactionEmoji = keyof typeof REACTIONS;
export const REACTION_EMOJIS = Object.keys(REACTIONS) as ReactionEmoji[];

export type PostKind = "post" | "event" | "poll" | "newsletter";

/** Served by `GET /feed/image/{id}`, which checks the post's audience. */
export type PostImageOut = {
  id: number;
  position: number;
  filename: string;
  content_type: string;
  size: number;
};

/** One row of `GET /feed/` (a `Page`, pinned first, then newest). */
export type PostOut = {
  id: number;
  kind: PostKind;
  /** Null once the author deleted their account ("Utilisateur supprimé"). */
  author: MemberCard | null;
  title: string | null;
  body_md: string | null;
  audience: "all" | "roles";
  audience_roles: string[];
  pinned: boolean;
  comments_enabled: boolean;
  event_id: number | null;
  poll_id: number | null;
  newsletter_id: number | null;
  images: PostImageOut[];
  /** Count per emoji, by glyph (`👍`…), for those anyone used. */
  reactions: Record<string, number>;
  /** The caller's own, by glyph. */
  my_reactions: string[];
  comment_count: number;
  created_at: string;
  updated_at: string;
  edited_at: string | null;
};

/** A post as the feed shows it: an automatic entry gets what it links to. */
export type FeedPost = PostOut & {
  event: { id: number; title: string; start_date: string } | null;
  poll: { id: number; question: string; closes_at: string | null } | null;
};

/** `POST /feed/` and `PUT /feed/{id}`. */
export type PostCreate = {
  title: string | null;
  body_md: string;
  audience: "all" | "roles";
  audience_roles: string[];
  comments_enabled: boolean;
  image_ids?: number[];
};

/** `GET /feed/{id}/comments` (a `Page`). */
export type CommentOut = {
  id: number;
  post_id: number;
  author: MemberCard | null;
  /** Null when deleted, except for moderators (admin, communication). */
  body: string | null;
  deleted: boolean;
  created_at: string;
  edited_at: string | null;
};

export type RevisionOut = { body: string; created_at: string };

// --- F8 polls (back/app/schemas/polls.py) ---

export type PollMode = "public" | "hidden" | "anonymous";
export type PollResultsVisibility = "always" | "after_vote" | "after_close";

/** `GET /poll/{id}` as the caller may see it: the server applies the visibility rules. */
export type PollOut = {
  id: number;
  creator: MemberCard | null;
  question: string;
  description: string | null;
  mode: PollMode;
  max_choices: number;
  /** Voting again replaces the earlier choices; always false for `anonymous`. */
  allow_vote_change: boolean;
  results_visibility: PollResultsVisibility;
  audience: "all" | "roles";
  audience_roles: string[];
  announce_in_feed: boolean;
  closes_at: string | null;
  closed_at: string | null;
  created_at: string;
  options: {
    id: number;
    label: string;
    position: number;
    /** Null while the caller may not see counts. */
    count: number | null;
    /** `public` polls only, once results are visible. */
    voters: MemberCard[] | null;
  }[];
  is_open: boolean;
  can_vote: boolean;
  /** Creator, staff, communication or admin: edit, close, delete. */
  can_manage: boolean;
  /** The caller's choices; empty for an anonymous poll (unknowable by design). */
  my_votes: number[];
  has_voted: boolean;
  /** Null while the caller may not see it. */
  voters_count: number | null;
  results_visible: boolean;
  /** Anonymous poll closed with too few voters to publish its results. */
  too_few_voters: boolean;
};

/** `POST /poll/` and `PUT /poll/{id}`. */
export type PollCreate = {
  question: string;
  description: string | null;
  mode: PollMode;
  max_choices: number;
  allow_vote_change: boolean;
  results_visibility: PollResultsVisibility;
  audience: "all" | "roles";
  audience_roles: string[];
  announce_in_feed: boolean;
  closes_at: string | null;
  options: string[];
};

// --- F6 messaging (back/app/schemas/conversations.py) ---

export type ConversationKind = "direct" | "group" | "event" | "role";

/** One row of `GET /conversation/` (a `Page`, latest activity first). */
export type ConversationOut = {
  id: number;
  kind: ConversationKind;
  /** Group name, event title or role name; null for a DM (show the other person). */
  title: string | null;
  /** The other person of a DM; null elsewhere, or once they deleted their account. */
  other_member: MemberCard | null;
  event_id: number | null;
  role: string | null;
  my_role: "owner" | "member";
  members_count: number;
  archived: boolean;
  /** False in announcement channels for non-staff, and once archived. */
  can_post: boolean;
  unread_count: number;
  last_message: MessageOut | null;
  last_activity: string;
};

/** One row of `GET /conversation/{id}/members`. */
export type ConversationMemberOut = MemberCard & {
  role: "owner" | "member";
  joined_at: string;
};

export type AttachmentOut = {
  id: number;
  filename: string;
  content_type: string;
  size: number;
  /** Shown in the thread (a re-encoded image); anything else downloads. */
  inline: boolean;
};

export type MessageOut = {
  id: number;
  conversation_id: number;
  sender: MemberCard | null;
  /** Null when deleted, except for admins outside DMs with include_deleted. */
  body: string | null;
  created_at: string;
  edited_at: string | null;
  deleted: boolean;
  attachments: AttachmentOut[];
};

/** `GET /conversation/{id}/messages?before_id=&limit=`: cursor pages, newest last. */
export type MessagesPage = { items: MessageOut[]; has_more: boolean };

// --- F7 storage (back/app/schemas/shared_folders.py) ---

export type SharedFolderPermission = "read" | "write" | "manage";

export type SharedFolderGrant = {
  role: string;
  permission: SharedFolderPermission;
};

/** Admin view: `GET /storage/shared-folders/` (a `Page`). */
export type SharedFolderAdminOut = {
  id: number;
  name: string;
  quota_bytes: number | null;
  roles: SharedFolderGrant[];
  /** False while Nextcloud hasn't created it yet (it was down). */
  in_nextcloud: boolean;
  created_at: string;
};

/** `POST` and `PUT /storage/shared-folders/`. */
export type SharedFolderIn = {
  name: string;
  quota_bytes: number | null;
  roles: SharedFolderGrant[];
};

// --- F12 expenses and budget (back/app/schemas/expenses.py, budget.py) ---

export type ExpenseKind = "purchase" | "reimbursement";
export type ExpenseStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "paid"
  | "canceled";

/** Served by `GET /expense/receipt/{id}`, which checks access. */
export type ReceiptOut = {
  id: number;
  filename: string;
  content_type: string;
  size: number;
  created_at: string;
};

/** One row of `GET /expense/` (a `Page`). Money is integer cents, EUR. */
export type ExpenseOut = {
  id: number;
  kind: ExpenseKind;
  requester: MemberCard | null;
  /** Snapshot kept on paid reimbursements, even after the account is deleted. */
  beneficiary_name: string | null;
  category_id: number;
  category_name: string;
  title: string;
  reason: string;
  amount_cents: number;
  spent_on: string | null;
  event_id: number | null;
  fiscal_year: number;
  status: ExpenseStatus;
  decided_by: MemberCard | null;
  decided_at: string | null;
  decision_note: string | null;
  paid_at: string | null;
  payment_reference: string | null;
  receipts: ReceiptOut[];
  created_at: string;
  updated_at: string;
  /** The requester, while it's pending. */
  can_edit: boolean;
  /** A finance role, never on one's own request. */
  can_decide: boolean;
};

/** `POST /expense/` and `PUT /expense/{id}`; receipts are uploaded separately. */
export type ExpenseCreate = {
  kind: ExpenseKind;
  category_id: number;
  title: string;
  reason: string;
  amount_cents: number;
  spent_on: string | null;
  event_id: number | null;
};

export type ExpenseCategoryOut = {
  id: number;
  name: string;
  archived: boolean;
};

export type BudgetLine = {
  allocated_cents: number;
  /** Approved, not paid yet. */
  committed_cents: number;
  spent_cents: number;
  remaining_cents: number;
};

/**
 * `GET /budget/summary?fiscal_year=` as the page shows it (the action renames
 * the backend's fields); `income` and `balance` for finance roles only.
 */
export type BudgetSummaryOut = {
  fiscal_year: number;
  categories: ({ category_id: number; name: string } & BudgetLine)[];
  total: BudgetLine;
  income?: { kind: string; amount_cents: number }[];
  income_total_cents?: number;
  balance_cents?: number;
};

// --- F11 payments and dues (#291 / #292, not merged yet) ---

export type PaymentKind =
  | "dues"
  | "ticket"
  | "donation"
  | "request"
  | "invoice";
export type PaymentMethod = "stripe" | "cash" | "cheque" | "transfer";
export type PaymentStatus =
  | "pending"
  | "succeeded"
  | "failed"
  | "canceled"
  | "refunded"
  | "partially_refunded";

/** `GET /payment/` (finance) and `GET /payment/me`, a `Page`. Integer cents, EUR. */
export type PaymentOut = {
  id: number;
  kind: PaymentKind;
  method: PaymentMethod;
  status: PaymentStatus;
  amount_cents: number;
  refunded_cents: number;
  /** Snapshot, e.g. "Billet — Gala 2026": still readable once the event is gone. */
  description: string;
  user: MemberCard | null;
  /** Public payers (donations, public links) leave a name instead of an account. */
  payer_name: string | null;
  payer_email: string | null;
  plan_id: number | null;
  event_id: number | null;
  request_id: number | null;
  note: string | null;
  created_at: string;
  paid_at: string | null;
  fiscal_year: number | null;
  recorded_by: MemberCard | null;
  /** A donor's message, finance only. */
  message?: string | null;
};

/** `POST /payment/manual`: a payment received by hand. */
export type ManualPaymentIn = {
  kind: PaymentKind;
  method: Exclude<PaymentMethod, "stripe">;
  amount_cents?: number | null;
  /** `YYYY-MM-DD`. */
  paid_at: string;
  note?: string | null;
  user_id?: number | null;
  payer_name?: string | null;
  payer_email?: string | null;
  plan_id?: number | null;
  event_id?: number | null;
  request_id?: number | null;
};

export type MembershipPlanOut = {
  id: number;
  name: string;
  description: string | null;
  amount_cents: number;
  billing: "one_off" | "subscription" | "both";
  period: "fiscal_year" | "rolling";
  rolling_interval: "month" | "year" | null;
  rolling_count: number | null;
  active: boolean;
};

export type MembershipOut = {
  id: number;
  /** The plan's name; null once the plan is deleted. */
  plan: string | null;
  valid_from: string;
  valid_until: string;
  by_subscription: boolean;
  payment_id: number | null;
};

/** `GET /membership/me`. */
export type MyMembershipOut = {
  up_to_date: boolean;
  current: MembershipOut | null;
  /** Newest first. */
  periods: MembershipOut[];
  subscription: {
    id: number;
    plan: string | null;
    status: string;
    current_period_end: string | null;
    cancel_at_period_end: boolean;
  } | null;
  /** Whether `POST /payment/portal` has a Stripe customer to open. */
  can_manage_billing: boolean;
};

/** A member's dues state, for the members list (`GET /membership/?status=`). */
export type DuesStatus = "up_to_date" | "expired" | "never";

/** One row of `GET /membership/` (a `Page`), finance only. */
export type MemberStatusOut = {
  member: MemberCard;
  status: DuesStatus;
  valid_until: string | null;
};

// --- F13 inventory and loans (back/app/schemas/inventory.py) ---

export type ItemKind = "consumable" | "equipment";
export type MovementReason =
  | "purchase"
  | "use"
  | "loss"
  | "adjustment"
  /** Recorded by POST /inventory/{id}/move, on both sides; never by hand. */
  | "move";
export type LoanStatus =
  | "requested"
  | "approved"
  | "rejected"
  | "canceled"
  | "out"
  | "returned"
  | "lost";

/** `GET /inventory/` (a `Page`), open to every account. */
export type ItemOut = {
  id: number;
  name: string;
  description: string | null;
  kind: ItemKind;
  location: string | null;
  unit: string;
  /** Owned stock; only movements change it. */
  quantity: number;
  /** quantity − reserved − out, computed by the server. */
  available: number;
  low_stock_threshold: number | null;
  /** `available` at or under the threshold. */
  low_stock: boolean;
  loanable: boolean;
  responsible: MemberCard | null;
  /** Served by `GET /inventory/{id}/photo`. */
  has_photo: boolean;
  archived: boolean;
  created_at: string;
  updated_at: string;
  /** Managers only, on `GET /inventory/{id}`. */
  movements?: MovementOut[] | null;
};

export type ItemCreate = {
  name: string;
  description: string | null;
  kind: ItemKind;
  location: string | null;
  unit: string;
  /** The initial stock; ignored on an update. */
  quantity: number;
  low_stock_threshold: number | null;
  loanable: boolean;
  responsible_id: number | null;
};

/** Managers only, on `GET /inventory/{id}`. */
export type MovementOut = {
  id: number;
  delta: number;
  reason: MovementReason;
  note: string | null;
  user: MemberCard | null;
  event_id: number | null;
  expense_id: number | null;
  created_at: string;
};

/** `GET /inventory/loan/` (a `Page`); borrower names reach managers only. */
export type LoanOut = {
  id: number;
  item_id: number;
  item_name: string;
  quantity: number;
  status: LoanStatus;
  from_date: string;
  due_at: string;
  event_id: number | null;
  requested_at: string;
  decided_at: string | null;
  decision_note: string | null;
  handed_out_at: string | null;
  returned_at: string | null;
  returned_quantity: number | null;
  condition_note: string | null;
  overdue: boolean;
  borrower: MemberCard | null;
  /** Someone without an account, on a manager's direct loan. */
  borrower_name: string | null;
  is_mine: boolean;
};

// --- F11d payment requests (#310, not merged yet) ---

/**
 * `GET /payment/request/{id}`. Finance roles get `public_url`, `targets`
 * and the totals; a member gets `paid` for themselves.
 */
export type PaymentRequestOut = {
  id: number;
  title: string;
  description: string | null;
  /** Null means the payer chooses the amount, within the global bounds. */
  amount_cents: number | null;
  audience: "members" | "public";
  active: boolean;
  /** Active, not expired and not full: it can still be paid. */
  open: boolean;
  expires_at: string | null;
  max_payments: number | null;
  created_at: string;
  paid?: boolean | null;
  public_url?: string | null;
  targets?: { member: MemberCard; paid: boolean }[] | null;
  payments_count?: number | null;
  collected_cents?: number | null;
};

/** `GET /public/pay/{token}`. */
export type PublicRequestOut = {
  title: string;
  description: string | null;
  amount_cents: number | null;
  open: boolean;
};

/** One row of `GET /event/{id}/tickets` (a `Page`), the event's organisers. */
export type TicketOut = {
  payment_id: number;
  member: MemberCard | null;
  payer_name: string | null;
  method: PaymentMethod;
  status: PaymentStatus;
  amount_cents: number;
  refunded_cents: number;
  paid_at: string | null;
};

// --- F10 documents (#315 / #316 / #318-#322) ---

export type DocumentType =
  | "receipt"
  | "invoice"
  | "tax_receipt"
  | "credit_note";
export type DocumentStatus = "draft" | "issued" | "paid" | "canceled";

/** What an invoice draft sends: `LineIn`. */
export type DocumentLineIn = {
  label: string;
  quantity: number;
  unit_cents: number;
};
export type DocumentLine = DocumentLineIn & { total_cents: number };

/** Another document, as a document points at it: `DocumentLinkOut`. */
export type DocumentLink = {
  id: number;
  type: DocumentType;
  number: string | null;
  total_cents: number;
};

/** `GET /document/` (finance) and `GET /document/me`, a `Page`. */
export type DocumentOut = {
  id: number;
  type: DocumentType;
  /** Null for drafts: a number is assigned only when issuing. */
  number: string | null;
  fiscal_year: number | null;
  status: DocumentStatus;
  recipient_user_id: number | null;
  recipient_name: string;
  recipient_address: string | null;
  recipient_email: string | null;
  recipient_siret: string | null;
  total_cents: number;
  payment_id: number | null;
  contact_id: number | null;
  request_id: number | null;
  issued_at: string | null;
  due_at: string | null;
  paid_at: string | null;
  sent_at: string | null;
  overdue: boolean;
  /** `/pdf` answers 409 until the worker has rendered it. */
  has_pdf: boolean;
  lines: DocumentLine[];
  credited_cents: number;
  credit_state: "partial" | "full" | null;
  credit_notes: DocumentLink[];
  /** A credit note's corrected documents: a donation's corrects its receipt and tax receipt. */
  corrects: DocumentLink[];
};

/** `InvoiceIn`: a contact, or a recipient typed in. */
export type InvoiceInput = {
  contact_id?: number | null;
  recipient_name?: string | null;
  recipient_address?: string | null;
  recipient_email?: string | null;
  recipient_siret?: string | null;
  /** `YYYY-MM-DD`; issuing answers 409 without it (L441-9). */
  due_at: string | null;
  lines: DocumentLineIn[];
};

export type BillingContactIn = {
  name: string;
  address: string;
  email: string | null;
  siret: string | null;
  vat_number: string | null;
  notes: string | null;
};
export type BillingContactOut = BillingContactIn & {
  id: number;
  created_at: string;
  last_invoiced_at: string | null;
};

// --- Settings (`GET /settings/`, admin) ---

/** `AppSettings`: every key the backend knows. Text keys may be null. */
export type AppSettings = {
  [key: string]: number | boolean | string | null;
  association_name: string | null;
  association_address: string | null;
  association_rna: string | null;
  association_siret: string | null;
  legal_vat_mention: string | null;
  invoice_payment_terms: string | null;
  bank_iban: string | null;
  bank_bic: string | null;
  association_logo_path: string | null;
  tax_receipts_enabled: boolean;
  tax_receipt_category: string | null;
  tax_receipt_purpose: string | null;
  tax_receipt_signatory_name: string | null;
  tax_receipt_signatory_role: string | null;
  tax_receipt_signature_path: string | null;
  fiscal_year_start_month: number;
};

/** Per key: default, bounds and meaning. `read_only` keys have their own route. */
export type SettingInfo = {
  default: number | boolean | string | null;
  min: number | null;
  max: number | null;
  max_length: number | null;
  description: string;
  read_only: boolean;
};

export type SettingsOut = {
  values: AppSettings;
  info: Record<string, SettingInfo>;
};

/** `PUT /settings/`: a key left out is unchanged, `null` resets it to its default. */
export type SettingsUpdate = Partial<
  Record<string, number | boolean | string | null>
>;
