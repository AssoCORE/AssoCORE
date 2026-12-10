# ROADMAP

Feature milestones from the Beta Test Plan. Each feature maps to a test ID (F1–F24).

---

## Step 1 — Foundation

| ID | Feature | Backend | Frontend | Status |
|----|---------|---------|----------|--------|
| F1 | **Auth & RBAC** | ✅ JWT login, bcrypt, full user/notification/reminder CRUD, `get_current_user` dep, role assignment with audit log (R1), invitation-only accounts (A2) | Login page, token storage, protected routes | In progress |
| F2 | **Cloud Storage** | Nextcloud admin routes functional; per-user proxy stubs | File explorer UI | In progress |
| F3 | **Event Management** | ✅ CRUD, registration with an optional capacity, event staff, organisers' registrant list (E1), event photos; one page for the calendar (multi-day events as bars, the user's reminders) and the list | | In progress |
| F4 | **Attendance** | ✅ Check-in by organisers, CSV sheet, counts kept after retention (E1) | Attendance sheet | In progress |

## Platform

Cross-cutting backend work that the features build on.

| Piece | Backend | Status |
|-------|---------|--------|
| Background worker | Pollers and claimable queue rows, no broker (`core/worker.py`) | ✅ Done |
| Real-time | Server-Sent Events, `GET /realtime/stream` | ✅ Done |
| GDPR baseline (P4) | Full export and erasure (#198), settings and retention purges (#199) | In progress: register for pre-existing data (#200), log and backup retention (#201) |

## Step 2 — Communication

| ID | Feature | Notes |
|----|---------|-------|
| F5 | **Newsletter** | Bulk email engine (SMTP integration). Part 1 done: `communication` role, consent log, double opt-in subscribers, unsubscribe links. Part 2 (backend) done: Markdown drafts with inline images, preview and test send, scheduled or immediate rate-limited sending to members, event registrants and subscribers, in-app read view |
| F6 | **Messaging** | Real-time chat over SSE. Backend done: DMs, groups, event chats and role channels, edits with versions, deletion trace, cursor history, attachments, one offline notification per conversation. Frontend next |
| F7 | **File Viewer and Office** | Native preview of PDF, images and text; office documents opened and edited in Nextcloud Office (Collabora, self-hosted); role-synced Team folders. Infrastructure done (#247): Collabora, Office and Team folders apps, 30-day trash/version/activity retention, nothing contacting outside services. API done (#249): streamed download, preview, thumbnails, zip of the personal space, Office opening embedded in AssoCORE. Shared folders per role and personal space per role done (#250). Front (#314): click or double-click to open, new documents, spreadsheets and presentations from Office's templates, video and audio streamed with byte ranges, each member's Nextcloud session kept between requests. Next: a redesign of sharing rights, per file or per person |
| F8 | **Polls** | Create & vote; live updates. Backend done: public, hidden and anonymous modes, results visibility, votes that can change or are final, role audiences, closing and frozen results |
| F9 | **Activity Feed** | Post feed on the main dashboard. Backend done: posts by audience, pins, event entries, comments with revisions, reactions, re-encoded images |

## Step 3 — Finance

Prerequisite (B0): backend done. `treasurer` role and `FINANCE_ROLES`, configurable fiscal year (September by default).

| ID | Feature | Notes |
|----|---------|-------|
| F10 | **Invoicing** | Automated PDF generation. Document core done (#315): gap-free numbered series per fiscal year, documents frozen at issue, PDFs rendered with WeasyPrint and stored once in Nextcloud, emailed as attachments; a receipt for every payment and a credit note for every refund; the association's identity and logo in the settings. Invoices to third parties done (#316): billing contacts, drafts, issue, paid by hand or by a payment link, cancelled by a credit note, overdue; tax receipts for donations behind a setting, asked on the donation form, issued by hand for cash gifts |
| F11 | **Stripe Payments** | Checkout for member dues. Backend core done (#291): one payment model, signed and idempotent webhook, manual payments, refunds (dashboard ones included), fake Stripe client until the account exists (#282). Dues done (#292): plans, membership periods, one-off and subscription dues (fiscal-year ones anchored to the fiscal-year start), Customer Portal, renewal reminders, former members' accounts deleted after 36 months. Paid event tickets done (#302): seats held by checkouts, card tickets refunded when the event is cancelled. Payment requests done (#310): to chosen members or a public link, fixed or free amount. Public donations done (#307), thanked by email; the `/don` page comes with the frontend |
| F12 | **Expense Tracker** | Log and categorize organizational spending. Backend done for spending (#274): purchase requests and expense claims, receipts (photos stripped of metadata), separation of duties, over-budget notes, categories, budgets per fiscal year, the spending summary. Income per payment kind, balance and the accountant's CSV done (#275) |
| F13 | **Inventory** | Stock management with low-stock alerts. Backend done (#283): items, movements linked to paid expenses, availability, one alert per crossing, loans from request to return with reminders. Moving stock between places (to the same item there or a copy), deleting an item entered by mistake |

## Step 4 — Advanced Tools

| ID | Feature | Notes |
|----|---------|-------|
| F14 | **Site Vitrine** | Public landing page, no login required |
| F15 | **Meeting Minutes** | Archived notes, searchable by date |
| F16 | **Personal Notes** | Private per-user scratchpad |
| F17 | **Kanban Board** | Drag & drop, persistent state |
| F18 | **Org Chart** | Visual member hierarchy |
| F19 | **KPI Dashboard** | Financial and growth charts |
| F20 | **Themes** | Dark / Light mode toggle |

## Step 5 — Mobile & International

| ID | Feature | Notes |
|----|---------|-------|
| F21 | **Mobile App** | Flutter + PWA responsive layout |
| F22 | **Localization** | FR / EN toggle across all UI strings |
| F23 | **Room Booking** | Reservation system, collision prevention |
| F24 | **Privacy Controls** | Per-user visibility settings |
