# AssoCORE API: Bruno collection

A [Bruno](https://www.usebruno.com/) collection that walks through the backend API end to end. Each request has
tests, so a run is also a smoke test of a running stack. It shows every backend feature without the frontend.

## Setup (once)

1. Start the stack from the repo root: `docker compose up --wait`.
2. Copy `bruno/.env.example` to `bruno/.env`, then set `ADMIN_PASSWORD` to the value in the repo-root `.env`.
   `bruno/.env` is gitignored.

## Run it

**In the Bruno app**: *Open Collection* → pick the `bruno/` folder → select the **local** environment (top right)
→ right-click the collection → *Run*. Or click through the requests one by one: each has a short **Docs** tab
saying what it shows.

**From the terminal**, in `bruno/`:

```bash
npx @usebruno/cli run --env local
```

Every request's tests are listed, followed by a pass/fail summary.

## What a run does

Folders run in order, and each uses what the previous ones created:

| Folder | Shows |
|---|---|
| 01 Health | Liveness and readiness (database, redis) |
| 02 Auth | Admin login; the admin creates a demo member, who logs in; token refresh and rotation; bad credentials refused |
| 03 Users | Profile, rectification, admin search (paginated), a member refused the user list, usernames locked, the member directory |
| 04 Notifications | Admin to member, read state, broadcast to a role, members can't send |
| 05 Reminders | A member's own reminders |
| 06 Events | Create, register, double registration refused, check-in; members see counts, not people; event staff see the registrants by name and the CSV sheet; others can't; members can't create |
| 07 Storage | Folder, upload, list, download, preview, thumbnail, the space as a zip, delete, in the admin's Nextcloud space: members have none by default (needs Nextcloud) |
| 08 Roles | The role list, an admin making the member staff, refusals (member, unknown role, last admin), the audit history, the member's notification |
| 09 My data | The member's GDPR export (profile, roles, notifications, reminders, events, Nextcloud link, role history, feed, polls), and an admin exporting it for them |
| 10 Password reset | Same answer for a real and an unknown address; the email read from Mailpit; the new password works and the old session is revoked (needs Mailpit and `MAIL_ENABLED=true`) |
| 11 API docs | The OpenAPI schema for admins only (the public docs are off in production) |
| 12 Settings | Members read the settings; an admin changes a retention period, out-of-bounds values and members are refused, `null` restores the default; the admin uploads the association's logo (re-encoded), anyone logged in reads it, members can't change it, the admin removes it; the same for the tax receipts' signature, which members can't see (needs Nextcloud for both) |
| 13 Invitations | Public sign-up is closed; the admin invites someone with a role, staff can't grant roles; the invitee reads the email in Mailpit, opens the link, creates their account and holds the role; the spent link, bulk invitations, revoking (the Mailpit steps need `MAIL_ENABLED=true`) |
| 14 Newsletter | The consent wording; the member starts unsubscribed and opts in; someone without an account subscribes and confirms from the email (double opt-in); admins find and delete subscribers, staff can't; a forged unsubscribe link is refused; the admin drafts a newsletter with an image and previews it, staff can't send it, a subject on two lines and a past schedule are refused, a test goes to the admin, the draft is deleted (needs Nextcloud for the image); the member is a plain member again |
| 15 Feed | The admin uploads a photo (its GPS metadata is stripped) and publishes a post with it; the member reads it, can't post, reacts, comments and edits the comment, whose first version stays readable; the admin is notified once, with a link; a staff-only post stays hidden from the member; pinning; a deleted comment leaves a placeholder (needs Nextcloud for the photo) |
| 16 Polls | A public poll: the member is told, sees the results only after voting, with names; members can't create polls. An anonymous poll: the vote leaves no trace of the choice and is final, even the creator sees only how many voted, and closing with one voter withholds the counts. A poll whose creator made votes final: a second vote is refused |
| 17 Messaging | A DM between the admin and the member: one per pair, unread count and read cursor, an edit keeps the earlier version, a deletion shows "message supprimé" whose content not even an admin reads in a DM. A group passes to the longest-standing member when its owner leaves, and goes once empty. An event's chat takes in its registrants read-only and is archived when the event is deleted. Attachments: a photo shows inline without its metadata, a web page only downloads, sandboxed. The offline admin gets one notification for the DM, read along with it |
| 18 Shared folders | Create, change and delete a Team folder granted to roles; members can't (needs Nextcloud) |
| 19 Finance | The fiscal year a date falls in, by default September to August; an admin moves its start to January |
| 20 Expenses | The admin budgets a category; the member, made staff, claims back more than its budget and attaches a photo of the receipt (stripped of its GPS position); a claim without receipt, staff deciding and an over-budget approval without reason are refused; the admin rejects it; the summary and the member's export; the admin's view with income and balance, and the accountant's CSV (needs Nextcloud for the receipt) |
| 21 Payments | The webhook refuses an unsigned event; the member's empty payment list; members can't record payments, and a donation needs a donor. No payment is recorded: completed ones are kept 10 years |
| 22 Inventory | The admin adds a projector; the member asks to borrow it; approving reserves it; members see availability, never the borrower; the member cancels; the item is archived |
| 23 Dues | The admin adds a plan; the member sees it, isn't up to date, opens a card checkout (a subscription is refused for a one-off plan); the admin sees who never paid; the used plan is archived, not deleted |
| 24 Tickets | The admin creates a one-seat event and prices it; free registration answers 402; the member's checkout holds the seat, so the event shows full; cancelling it cancels the checkout |
| 25 Payment requests | The admin asks the member for a fixed amount; the member sees it, can't change the amount, opens the checkout; the request is closed; a public free-amount link is shown without an account, then deleted |
| 26 Donations | A donation below the minimum is refused; anyone opens a donation checkout without an account |
| 27 Documents | The member has no documents yet and can't list everyone's; the admin lists the receipts; someone else's document answers 404 |
| 28 Invoices | The admin adds a billing contact, members can't see contacts; the admin drafts an invoice for it and edits it; without a due date it isn't issued; members can't draft; the draft and the contact are deleted; a tax receipt needs a recorded donation |
| 99 Cleanup | Logout revokes the token, then the demo member is deleted (GDPR erasure), and the demo expense category with them |

The admin's token (`accessToken`) is the default auth for every request. Requests that need a member's point of
view override it with `memberToken`. Each run registers a new demo member (`demo_<timestamp>`) and deletes it at
the end, so runs leave nothing behind.

**Login is rate-limited** to 5 attempts per minute per client, and a run makes 4. Two full runs within the same
minute therefore end in `429`: wait a minute between them.

## Watching real-time events

`GET /realtime/stream` stays open until the token expires (15 minutes), so it isn't part of a run. Watch it
from a terminal instead: copy `accessToken` from Bruno's runtime variables (after *Log in as the admin*), then

```bash
curl -N -H "Authorization: Bearer <accessToken>" http://localhost:8000/realtime/stream
```

The stream starts with `event: ready`. Send the admin a notification from Bruno (*04 Notifications*, with
`user_id` set to the admin's id) and an `event: notification` line appears right away. `: ping` lines keep the
connection alive in between.

## Adding requests

A backend PR that adds or changes a route adds its request here, in the matching folder, with tests for the
success case and for the main refusal (403, 409, 422…). Copy an existing `.bru` file for the format. Keep `seq`
in order, and set `auth: inherit` (admin), `auth: none` (public) or a `memberToken` bearer.
The file name comes from the request's `name`: keep it valid on Windows, with none of `: < > " / \ | ? *`,
or the repository can't be cloned there.
