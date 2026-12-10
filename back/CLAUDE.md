# Backend

FastAPI with async SQLAlchemy (MariaDB in the stack, SQLite in tests), redis, and Nextcloud through `nc-py-api`.
`uv run dev` serves on :8000 outside Docker, given a reachable MariaDB.

## Routes

- Every module in `app/routes/` that exports `router: APIRouter` is mounted automatically, at the app root
  (`/user/...`, `/event/...`). There is no `/api` prefix.
- Put access gates on the router, `APIRouter(dependencies=[Depends(require_admin)])` or
  `require_roles("staff", "admin")`, so a route added later inherits them. `Depends(get_current_user)` handles
  token validation, revocation and the 401.
- List endpoints return `Page[T]` (`{items, total, limit, offset}`) through `paginate()` with
  `limit_param()` / `offset_param()`. Filter in SQL: filtering a page afterwards returns short pages and a
  `total` that disagrees with them.
  The one exception is chat history (`GET /conversation/{id}/messages?before_id=`, `{items, has_more}`):
  offsets shift as messages arrive, so it pages with a cursor.
- Pydantic schemas (`schemas/classes.py`) and ORM models (`db/models.py`) stay separate. Validation lives in
  the schemas, and `front/lib/auth/schemas.ts` mirrors the password, phone and email rules exactly: change both
  together, or users get 422s the form didn't warn about.
- `UserOut` deliberately carries no notifications or reminders: clients use their paginated routes.
- With `ENVIRONMENT=production` (compose prod profile, k8s), `/docs`, `/redoc` and `/openapi.json` are off.
  Admins get the schema from `GET /admin/openapi.json`.

## Database

- Async SQLAlchemy cannot lazy-load. Load the relationships a route reads with `selectinload` (`_user_q()` in
  `routes/user.py`; `_deletable_user_q()` for everything a cascading delete touches). A relationship read on
  every request declares `lazy="selectin"` on the model instead (`User.nc_account`).
- There are no migrations: `metadata.create_all` creates missing tables but never adds a column to an existing
  one. While no production database exists, add the column to the model and reset dev databases: from the repo
  root, `docker compose down`, delete `data/db` and `data/nextcloud` as root (Nextcloud's database is in the same
  MariaDB), then `docker compose up --wait`. Say so in the PR. Introduce Alembic before the first production.
- `DATABASE_URL`, when set, replaces the `MYSQL_*` variables entirely.
- The backend never holds MariaDB's root password: `docker/mariadb/initdb/` creates its database and user (and
  Nextcloud's, apart) on MariaDB's first start, in compose and k8s alike. `init_db()` only creates tables.
- SQL logging is off. `SQL_ECHO=1` turns it on for local debugging, always with `hide_parameters=True`: bound values
  are personal data and stay out of logs (#341).

## Notifications

Only `core/notifications.py` writes the `notifications` table. Call `notify()` / `notify_many()` /
`notify_role()` after committing the work that triggered them. They commit or roll back on their own and
swallow every exception, so a failed notification costs only itself, provided the triggering work is already
committed. `POST /user/notification/` raises normally, since creating one is its whole purpose.
A trigger that repeats (comments on a post, messages in a conversation) uses `upsert_notification()`, which
rewrites the notification it made last time; the feature records which one in its own table
(`post_notifications`). `link` (a frontend path, in `notification_links`) makes it clickable.

## Export and erasure (GDPR)

- `GET /user/me/export` (and admins' `GET /user/{id}/export`) is built from sections: a feature storing personal
  data registers `@export_section("name")` next to its code. Leave out other people's IDs (senders, admins).
- `DELETE /user/me` and `DELETE /user/{id}` call `erase_user()` (`core/erasure.py`), which runs every
  `@erasure_step` then deletes the user in one commit. A step deletes the user's rows or nulls the foreign keys
  that must outlive the account (never other people's data), and doesn't commit. Steps are explicit because
  SQLite, in tests, ignores `ON DELETE`.
- `tests/test_log_guard.py` fails the build when a log call passes a username, email, token, message body…

## Mail

- `core/mail.py` `send_mail(to, subject, body, html=None, *, purpose=...)` is the only way out. It never raises:
  it returns False on failure, and logs only `purpose`, never the address, subject or body.
- With `MAIL_ENABLED=false` nothing is sent. In dev, compose's Mailpit catches everything at http://localhost:8025.
- Do slow or revealing mail work after the response (`BackgroundTasks`), as `/user/password/forgot` does: its
  202 must take as long for an unknown address as for a real one.

## Roles

Only `core/roles.py` `set_roles(session, user, names, changed_by)` changes a user's roles (the seeder aside).
It keeps `member` whatever it is given, refuses unknown names (`UnknownRoles` → 422) and demoting the last
admin (`LastAdmin` → 409), writes a `role_changes` audit row per grant or revoke, commits, then notifies the user
and runs every `on_roles_changed` hook. A feature reacting to role changes (chat channels, Nextcloud groups…)
registers a hook instead of being called from the route; hooks run after the commit, best-effort, failures
logged by ID. Changes apply on the next request: `get_current_user` reads roles from the database each time.

Schemas for a new domain go in their own module (`schemas/roles.py` is the first), not in `classes.py`.

## Real-time

`GET /realtime/stream` is Server-Sent Events (`core/realtime.py`): the Next.js server proxies it for the
browser, Flutter opens it directly, both with the usual bearer token.
- After committing, call `publish(channel, event, payload)`. It never raises. Payloads are hints (IDs,
  counters), never the only copy of the data: there is no replay, and clients refetch over REST after a
  reconnect. Notifications already send `notification` with their ID.
- Channels: `user_channel(id)`, which every stream follows, and topics `<kind>:<id>`. A feature makes its topic
  followable with `@topic("poll")` on a guard deciding who may listen; unregistered kinds are refused.
- Streams end at the token's expiry (`event: expired`) and ping every `REALTIME_PING_SECONDS`. The route closes
  its DB session before streaming: a held session would pin a pooled connection for up to 15 minutes.

## Background worker

`core/worker.py` runs one in-process loop, started in `lifespan`, on every backend replica. There is no broker:
redis isn't persistent in our deployments, so domain rows are the queue.
- Register work with `@poller("name", every=timedelta(days=1))` on `async def tick(session) -> int`, in a module
  the app imports at startup. Return how many rows were processed: the loop runs again at once while any
  poller finds work, and otherwise sleeps `WORKER_INTERVAL_SECONDS`. A poller with `every` waits its period only
  after a run that found nothing, so a batched purge drains its backlog. A poller that raises is retried after
  5 s, doubling up to its period: the first pass at every start races Nextcloud's boot (#413).
- Rows claimed across replicas use `QueueRowMixin` + `claim()` / `complete()` / `fail()` (SKIP LOCKED with a
  lease, retries with exponential backoff). Delivery is at-least-once: a row in flight during a crash is
  claimed again, so its work must be safe to repeat.
- GDPR retention purges are pollers (`.claude/rules/gdpr.md`) reading their period from the settings. Those for
  tables without a feature module of their own (notifications, reminders) live in `core/retention.py`.
- `GET /health` reports the loop's last tick without failing on it: a growing `seconds_since_tick` means a
  stalled worker.

## Settings

`core/settings.py` `AppSettings` declares every association-wide setting with its default and its bounds
(`Field(default, ge=, le=)`); the `settings` key/value table stores only what admins changed. A feature adds a
field there and reads it with `load_settings(session)` where it is used (at each purge run), so a change
applies without a restart. A stored value outside the bounds falls back to the default. `PUT /settings/` (admin)
takes the keys to change, and `null` resets one.
The `nc_*_retention_days` keys are Nextcloud's, which no Nextcloud API can set: Nextcloud pulls them from the
public `GET /public/nextcloud/retention` every 5 minutes (`docker/nextcloud/hooks/20-retention.sh`, #380).

## Finance

- Money is integer cents. Finance routes gate on `FINANCE_ROLES` (treasurer, admin): staff get no finance rights.
- A row that belongs to a fiscal year stores `fiscal_year`, computed once with `core/finance.py`
  `fiscal_year_of()`, so changing `fiscal_year_start_month` never moves history.
- Whatever is numbered per fiscal year (F10's documents) registers `@fiscal_year_lock`: while it answers True for
  the current year, `PUT /settings/` refuses a new start month (409), so number sequences can't overlap.
- Accounting records (paid expenses, payments, documents) are purged after `accounting_retention_years` (10 at
  least, the legal floor) counted from the end of their fiscal year, never by a shorter setting.
- Expenses (F12): `core/expenses.py` holds the rules, `routes/expenses.py` and `routes/budget.py` the routes. A
  `/budget/category/...` route must stay above `/budget/{fiscal_year}/{category_id}`: FastAPI tries routes in order
  and answers 422 on the first whose pattern matches, without trying the next.

## Payments

- `core/payments.py` `succeed()` is the only way a payment becomes `succeeded`, and its `fulfil()` the only code
  applying the effect. A feature selling something registers `payment_kind("ticket", apply=, undo=, after=,
  manual=)`: `apply`/`undo` run in the transaction and must be safe to repeat, `after` (mail, notifications) runs
  after the commit. Stripe events go to `@on_stripe_event("invoice.paid")` handlers, which commit their own work.
- A card payment is found by its Checkout session or invoice ID from the signed webhook, never by metadata or a
  redirect. `start_checkout()` opens one for a pending payment and sets the 30-minute hold.
- A handler that can't act yet (an `invoice.paid` before its Checkout's completion) raises `RetryLater`, and so does
  `StripeUnavailable`: the webhook answers 503 without recording the event, and Stripe delivers it again.
- Dues (`core/dues.py`): the `dues` kind's `apply` is the only writer of `memberships`. A subscription invoice passes
  its period through `payment.dues_period` (a plain attribute, not a column). Fiscal-year subscriptions can't be one
  Checkout: Stripe refuses a one-time item with `proration_behavior=none`, so the first year is a one-off payment.
- Stripe calls go through `core/stripe_client.py` `get_stripe()`; tests install a `FakeStripe` with `set_stripe()`.
  The real client runs the sync SDK in a thread: the SDK's async calls need httpx, which production doesn't ship.

## Documents

- `core/documents.py` `issue()` numbers a document in the caller's transaction (one gap-free series per type and
  fiscal year, `document_counters` locked) and freezes what it prints into `snapshot`. An issued document is
  never edited or deleted: `credit()` issues a credit note, capped at what is left uncredited.
- Every payment gets a receipt and every refund a credit note through `payments.on_fulfil` / `on_refund` hooks:
  work every payment needs, whatever its kind, registers a hook rather than being called from `payments.py`.
- Automatic documents can't fail a payment: with the association's identity incomplete they are issued anyway and
  their delivery waits for it. Documents issued by hand pass `strict=True` and answer 409 with the missing keys.
- Invoices (`core/invoices.py`) are the only documents with drafts and the only ones edited (`PUT /document/{id}`,
  drafts only). They are paid through the `invoice` payment kind or a payment request's link, both by an
  `on_fulfil` hook. Tax receipts (`core/tax_receipts.py`) are off until `tax_receipts_enabled`.
- The worker renders (WeasyPrint, `app/templates/documents/`, the font ships there), stores the PDF once under
  `AssoCORE/Documents/` and mails it. Tests replace `documents.html_to_pdf`; the one real rendering test is
  skipped without pango (`docker/backend.Dockerfile` installs it).

## Inventory

- `core/inventory.py` holds the rules, `routes/inventory.py` the routes. Change `quantity` only with
  `apply_movement()` on an item from `locked_item()`, then commit through `_commit_and_alert()`, which re-arms or
  sends the low-stock alert.
- `locked_item()` locks the row by ID and refreshes only its columns. A `populate_existing` re-read would also reset
  the eagerly loaded `responsible`, who may be the caller, and with them the roles the request already loaded.
- Members never see who borrowed what: `LoanOut` names the borrower only for the borrower and managers.

## Accounts and invitations

- Accounts are created by invitation (A2): staff and admins `POST /invitation/`, the invitee accepts at
  `POST /public/invitation/{token}/accept` and is logged in. `POST /user/` is admin-only, for support cases.
- Every account goes through `core/accounts.py`: `add_account()` (checks, `member`, the `NextcloudAccount` row,
  no commit), the caller's commit, then `finish_account()` (Nextcloud provisioning or a queued retry). Extra
  roles go through `set_roles()` afterwards, so they are audited. Tests patch `app.core.accounts.provision_nc_user`.
- Tests create users with `tests/helpers.py` `register(client, payload)`, which posts as a dedicated test admin.
- `routes/public.py` holds the unauthenticated routes besides login and password reset; rate-limit each one.

## Events

- `EventOut` shows counts, the caller's own status and `staff: [MemberCard]`, never who registered or attended.
  Organisers (`_is_organiser()`: the event's staff, its creator, the `staff` role, admins) read
  `GET /event/{id}/registrants` (and `.csv`) and check people in.
- Members see each other as `schemas/members.py` `MemberCard` (names, username): never an email or phone.
  `GET /directory/` is the member-facing search; `GET /user/` stays admin-only.
- Paid events (`core/tickets.py`): capacity is registrations plus open ticket checkouts (`seats_taken()`), counted
  under `lock_event()`. `delete_event` calls `cancel_event()` first, which queues card tickets for a refund (`core/refunds.py`).
  A replaced or expired checkout can still be paid (expiring it at Stripe may fail), and `succeed()` accepts it:
  `_apply` re-checks the seat and refunds what it can't register, and `_undo` keeps a seat another ticket paid for.
- Counts are rows plus `event_stats`: `purge_event_attendance` folds registrations and attendance into it after
  `event_retention_months`.

## Newsletter consent

- Consent is opt-in only. `newsletter_consents` is append-only: a person's status is their latest row
  (`core/newsletter.py` `set_user_consent()`, `is_subscribed()`). Never edit a published
  `NEWSLETTER_CONSENT_WORDING` version: add a new one, so each row still shows what was agreed to.
- External subscribers confirm by email (double opt-in). Unsubscribing deletes them and their log.
- Unsubscribe links are `unsubscribe_token()` (an HMAC with `SECRET_KEY`, no expiry). The one-click
  `List-Unsubscribe` URL points at the frontend (`/api/newsletter/unsubscribe`), which forwards to
  `POST /public/newsletter/unsubscribe`: the API isn't public.
- Roles: `NEWSLETTER_WRITERS` (staff, communication, admin), `NEWSLETTER_SENDERS` (communication, admin).
- Sending is `core/newsletters.py`: recipients are resolved once when sending starts, as `newsletter_deliveries`,
  and the worker sends `NEWSLETTER_RATE_PER_MIN` a minute, shared by every newsletter and replica, over one SMTP
  connection (`mail.send_batch`). Each batch claims its rows with a lease (`locked_until`) and writes results by
  row ID, so an opt-out or erasure may delete a row mid-batch. Bodies are
  Markdown without raw HTML, cleaned again by nh3; images are only the newsletter's own `asset:<id>`, sent as `cid:`
  parts, so nothing remote can track a reader.
- Newsletter routes use `{newsletter_id:int}`: a bare `{id}` would match `/newsletter/subscribers` first and 422.

## Activity feed

- `core/feed.py` holds the rules, `routes/feed.py` the routes. `visible_to(user)` is the audience filter in
  SQL (admins read everything, authors their own posts); a post a reader may not see answers 404, as if it
  didn't exist.
- Automatic entries come from their feature: `add_event_entry()` in the event's own transaction, and
  `delete_posts()` before the object goes. `poll_id` and `newsletter_id` have no foreign key (their tables
  came later), so F8 and F5 delete or detach their entries themselves.
- Real-time hints go to `feed:all` or `feed:<role>` (plus `feed:admin`) and the author: a client follows
  `feed:all` and one topic per role it holds.
- Images: every upload goes through `core/images.py` `reencode()` (strips EXIF, WebP out; `mail_safe=True` gives JPEG/PNG for email), and is stored
  by `core/app_files.py` in the admin Nextcloud under `AssoCORE/`, served by the API after its access check.
  The composer uploads before the post exists (`POST /feed/images`, attached by `image_ids`); unattached
  uploads go after 24 h, and a daily reconcile deletes files no row references. Tests replace `app_files`.

## Polls

- `core/polls.py` holds the rules, `routes/polls.py` the routes. Three modes: `public` (names shown), `hidden`
  (counts only, admins included), `anonymous`. Who sees counts when is `results_visible()`.
- `anonymous` keeps who voted (`poll_participations`, no timestamp) and the tally (`poll_option_counts`) in two
  unlinked tables, written in one transaction. Never add a column, log line or real-time event that links a
  voter to an option, and keep MariaDB's binary and general logs off: startup logs an error if either is on.
- Closing (`close_poll()`, a poller for `closes_at`) freezes `poll_option_counts` and `voters_count`, so purged
  votes and deleted accounts never change closed results. Requests close a due poll before answering.

## Messaging

- `core/messaging.py` holds the rules; `routes/conversations.py` and `routes/messages.py` the routes. Kinds:
  `direct` (one per pair, `direct_key`), `group` (an owner), `event` and `role` (synced, announcement-style).
- Event chat and role channel rows follow eligibility: the event routes call `sync_event_member()` in their
  transaction, `on_roles_changed` calls `sync_user()`, `check_membership()` re-checks the caller on every
  request, and `reconcile_conversations` repairs the rest hourly (new accounts get `member` outside
  `set_roles()`). A non-member gets 404.
- Deleted messages keep their content for `deleted_content_retention_days`: stripped from every response,
  except for admins outside DMs with `?include_deleted=true`. Never show a DM's deleted content.
- Real-time hints go to every member's `user:{id}` channel (`tell_members()`).
- Attachments are uploaded first (`POST /conversation/{id}/attachments`), then sent by `attachment_ids`. Their
  type is sniffed from the bytes (`sniff()`), photos are re-encoded (`reencode()`, WebP, no EXIF, GIFs
  kept as they are); only `INLINE_TYPES` images are served inline, everything else
  downloads with `nosniff` and a sandboxing CSP. Purges return the files to remove after the commit.
- Offline members get one notification per conversation (`notify_offline()`, recorded in
  `conversation_notifications`), "offline" meaning no `presence:{id}` key, which the SSE stream refreshes.
  Above `FANOUT_INLINE_MAX` members it runs from `message_fanouts` in the worker.

## Auth

- Access tokens last 15 min, refresh tokens 30 days. `POST /user/refresh` takes the refresh token in the body
  (no `Authorization` header: the access token is expected to be expired) and rotates it. The new token keeps
  its predecessor's expiry, so refreshing never extends a session.
- Replaying a used refresh token within `REFRESH_GRACE_SECONDS` (10 s) returns the same replacement pair, so
  concurrent tabs converge. Replaying it later counts as theft and revokes the whole token family.
- Revocation state lives in redis DB 1 (Nextcloud uses DB 0). With redis down, revocation checks are skipped
  (`AUTH_REDIS_STRICT=false`) but refresh and logout return 503.
- Rate limits key on the real client IP. The BFF sends it in `X-Client-IP`, proven by `BFF_SHARED_SECRET` in
  `X-BFF-Secret`. Without the right secret the header is ignored and the socket address is used, which is
  the Next.js server's and so one limit for everyone. In k8s, uvicorn rewrites the socket address from
  Traefik's `X-Forwarded-For` (`FORWARDED_ALLOW_IPS`), so the mobile app's clients are told apart too (#351).

## Nextcloud

- Every user has a matching Nextcloud account. Its password derives from `SECRET_KEY` + username, unless the
  user linked their real account (`POST /nextcloud/link/init` → browser approval →
  `GET /nextcloud/link/poll/{handle}`), which stores an app password encrypted by `core/crypto.py` that
  `storage.py` prefers.
- Login re-checks the account at most every `NC_PROBE_INTERVAL_HOURS` and re-provisions it when missing,
  but never resets a linked account's password.
- Every user has a `NextcloudAccount` row from registration; read the Nextcloud login from it, never from
  `username`. Usernames can't change (`PUT /user/me` answers 422): Nextcloud logins can't be renamed.
- Changes Nextcloud must not miss go through `nextcloud_jobs` (`core/nextcloud_jobs.py`): `delete` on erasure,
  `update` after a name or email change, `provision` when registration couldn't reach Nextcloud, `sync` for the
  role groups and personal quota (`core/shared_folders.py`). The worker retries them with backoff and deletes
  each row on success; a daily reconcile re-queues exhausted jobs, fills in missing rows and queues everyone's sync.
- `SharedFolderRole.role` is empty on a grant created in the same session, and async can't load it lazily: read
  role names with `role_names_by_id()`.
- Nextcloud answers 400 to a `Host` it doesn't trust, so the host in `NEXTCLOUD_URL` must be trusted: in
  compose `nextcloud` is in `NEXTCLOUD_TRUSTED_DOMAINS`. In k8s `OVERWRITEHOST` does it and makes Nextcloud's
  links public by itself, so `to_public_url()` (an `http://` prefix swap) only matters in compose (#350).
- nc-py-api reads a whole download into memory before returning it. File bodies reach the client through
  `core/nc_http.py` instead, which relays Nextcloud's response chunk by chunk (#249).

## Production secrets

- `SECRET_KEY`: a strong random value; the default is a placeholder.
- `BFF_SHARED_SECRET`: the same value on the backend and the frontend. In k8s it lives in its own `bff-secret`,
  read by both Deployments and generated by `k8s/01-secrets/create-app-secrets.sh`.
- `NC_APP_PASSWORD_KEY`: an independent Fernet key. It otherwise derives from `SECRET_KEY`, so one leak would
  decrypt every stored app password.
- `ADMIN_PASSWORD`: without it no admin account is seeded.
- Mail: in k8s, `MAIL_ENABLED`, `MAIL_FROM` and `SMTP_*` live in `mail-secret`, built from `k8s/.env` by
  `create-app-secrets.sh`, which refuses `MAIL_ENABLED=true` without `SMTP_HOST` and `MAIL_FROM`.
