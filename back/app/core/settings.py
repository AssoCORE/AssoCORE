"""Association-wide settings, configurable by admins (`GET/PUT /settings/`).

`AppSettings` declares every key with its default and bounds; the `settings`
table holds only the values an admin changed. A feature adds its key here:

    my_feature_retention_days: int = Field(30, ge=1, le=3650, description="...")

`ge`/`le` are the bounds the API enforces: legal floors for financial data, 1
otherwise. Read values with `load_settings(session)` where they are used (a
purge at each run), so a change applies at the next run without a restart.
"""

import logging
from datetime import datetime, timezone
from typing import Any, get_args

from annotated_types import Ge, Le, MaxLen
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from pydantic.fields import FieldInfo
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure import erasure_step
from app.core.export import export_section

log = logging.getLogger(__name__)


class AppSettings(BaseModel):
    # Strict: "12" or true is refused rather than read as 12 or 1.
    model_config = ConfigDict(extra="forbid", strict=True)

    notification_retention_months: int = Field(
        12,
        ge=1,
        le=120,
        description="Notifications are deleted this many months (30 days each) after they were sent",
    )
    reminder_retention_days: int = Field(
        30,
        ge=1,
        le=3650,
        description="Reminders are deleted this many days after their date",
    )
    event_retention_months: int = Field(
        24,
        ge=1,
        le=120,
        description="Who registered for and attended an event is deleted this many months (30 days each) after it ends; the counts stay",
    )
    invitation_retention_days: int = Field(
        30,
        ge=1,
        le=365,
        description="Expired and revoked invitations are deleted this many days after they ended",
    )
    role_audit_retention_months: int = Field(
        24,
        ge=1,
        le=120,
        description="Role grants and revocations are deleted this many months (30 days each) after the change",
    )
    feed_post_retention_months: int = Field(
        24,
        ge=1,
        le=120,
        description="Feed posts, with their comments, reactions and images, are deleted this many months (30 days each) after they were published",
    )
    poll_vote_retention_days: int = Field(
        365,
        ge=1,
        le=3650,
        description="Who voted for what in a poll is deleted this many days after it closed; the results stay",
    )
    message_retention_months: int = Field(
        24,
        ge=1,
        le=120,
        description="Chat messages are deleted this many months (30 days each) after they were sent",
    )
    archived_chat_retention_months: int = Field(
        12,
        ge=1,
        le=120,
        description="Archived event chats are deleted, with their messages, this many months (30 days each) after archiving",
    )
    deleted_content_retention_days: int = Field(
        30,
        ge=1,
        le=365,
        description="Deleted comments and messages keep their content, visible to moderators only, this many days before it is erased",
    )
    # Applied by Nextcloud itself: docker/nextcloud/hooks/20-retention.sh pulls them
    # from GET /public/nextcloud/retention every 5 minutes (#380).
    nc_trash_retention_days: int = Field(
        30,
        ge=1,
        le=365,
        description="Deleted files stay in Nextcloud's trash at most this many days (sooner when the account runs out of space)",
    )
    nc_versions_retention_days: int = Field(
        30,
        ge=1,
        le=365,
        description="Older versions of Nextcloud files are kept at most this many days (sooner when the account runs out of space)",
    )
    nc_activity_retention_days: int = Field(
        30,
        ge=1,
        le=365,
        description="Nextcloud's activity entries (who changed which file) are deleted this many days after the change",
    )
    # Personal space by role (#250): a member gets the largest quota among their
    # roles, applied through the nextcloud_jobs queue. Lowering one never deletes
    # files: Nextcloud refuses new uploads above it. Shared folders don't count.
    nc_quota_member_mb: int = Field(
        0,
        ge=0,
        le=1048576,
        description="Personal Nextcloud space of the member role, in MB (0: none, only the shared folders)",
    )
    nc_quota_staff_mb: int = Field(
        2048,
        ge=0,
        le=1048576,
        description="Personal Nextcloud space of the staff role, in MB",
    )
    nc_quota_communication_mb: int = Field(
        2048,
        ge=0,
        le=1048576,
        description="Personal Nextcloud space of the communication role, in MB",
    )
    nc_quota_treasurer_mb: int = Field(
        2048,
        ge=0,
        le=1048576,
        description="Personal Nextcloud space of the treasurer role, in MB",
    )
    nc_quota_admin_mb: int = Field(
        2048,
        ge=0,
        le=1048576,
        description="Personal Nextcloud space of the admin role, in MB",
    )
    # Finance (B0). Changing it is refused (409) once a document has been issued in
    # the current fiscal year: core/finance.py `check_start_month_change()`.
    fiscal_year_start_month: int = Field(
        9,
        ge=1,
        le=12,
        description="The month the fiscal year starts in (9: September, the school year). A fiscal year is named after the year it starts in",
    )
    expense_request_retention_months: int = Field(
        12,
        ge=1,
        le=120,
        description="Rejected and canceled expense requests, with their receipts, are deleted this many months (30 days each) after the decision",
    )
    payment_attempt_retention_days: int = Field(
        30,
        ge=1,
        le=365,
        description="Payments never completed (failed, canceled or abandoned checkouts) are deleted this many days after they were started",
    )
    loan_retention_months: int = Field(
        12,
        ge=1,
        le=120,
        description="Who borrowed equipment is removed from a loan this many months (30 days each) after it closed",
    )
    inventory_movement_author_retention_months: int = Field(
        24,
        ge=1,
        le=120,
        description="Who recorded a stock movement is removed from it this many months (30 days each) later; the quantities stay",
    )
    dues_reminder_days: int = Field(
        14,
        ge=1,
        le=60,
        description="Members whose one-off dues run out are reminded this many days before the end of their membership",
    )
    former_member_retention_months: int = Field(
        36,
        ge=12,
        le=120,
        description="A former member's account is deleted this many months (30 days each) after their last membership ended, with a warning email 30 days before. Accounts with another role than member are kept",
    )
    payment_request_retention_months: int = Field(
        12,
        ge=1,
        le=120,
        description="A closed payment request (deactivated or past its end), with the list of members it asked, is deleted this many months (30 days each) after it closed. Its payments stay",
    )
    donation_message_retention_months: int = Field(
        12,
        ge=1,
        le=120,
        description="The message a donor leaves with a donation is deleted this many months (30 days each) after it was given. The donation itself is an accounting record",
    )
    # The legal floor: Code de commerce L123-22.
    accounting_retention_years: int = Field(
        10,
        ge=10,
        le=30,
        description="Accounting records (payments, paid expenses and their receipts) are deleted this many years after the end of their fiscal year. The law requires at least 10",
    )
    # The association's identity, printed on every document (F10) and copied into
    # it when it is issued: changing them never changes an issued document.
    association_name: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description="The association's legal name, printed on its receipts and invoices",
    )
    association_address: str | None = Field(
        None,
        min_length=1,
        max_length=500,
        description="The association's postal address (its registered office), printed on its documents",
    )
    association_rna: str | None = Field(
        None,
        pattern=r"^W\d{9}$",
        description="The association's RNA number (W followed by 9 digits), from its declaration at the prefecture",
    )
    association_siret: str | None = Field(
        None,
        pattern=r"^\d{14}$",
        description="The association's SIRET (14 digits), if it has one",
    )
    legal_vat_mention: str | None = Field(
        "TVA non applicable, art. 293 B du CGI",
        min_length=1,
        max_length=300,
        description="The VAT mention printed on documents: no VAT is computed. Ask the accountant which one applies",
    )
    invoice_payment_terms: str | None = Field(
        None,
        min_length=1,
        max_length=1000,
        description="Payment terms printed on invoices: between businesses, the late-payment penalty rate and the 40 € fixed recovery indemnity are mandatory",
    )
    bank_iban: str | None = Field(
        None,
        pattern=r"^[A-Z]{2}\d{2}[A-Z0-9 ]{10,40}$",
        description="The association's IBAN, printed on invoices for bank transfers",
    )
    bank_bic: str | None = Field(
        None,
        pattern=r"^[A-Z0-9]{8}([A-Z0-9]{3})?$",
        description="The association's BIC, printed on invoices next to the IBAN",
    )
    # Set by POST/DELETE /settings/logo, never by PUT (INTERNAL below).
    association_logo_path: str | None = Field(
        None,
        max_length=255,
        description="The association's logo, printed on its documents. Uploaded on its own route",
    )
    # Tax receipts (reçus fiscaux, CERFA 11580). Off: issuing one when the
    # association isn't eligible exposes it to a fine. `updated_by` records who
    # turned them on.
    tax_receipts_enabled: bool = Field(
        False,
        description="Issue tax receipts (reçus fiscaux) for donations. Only for associations of general interest (intérêt général) or of public utility: an ineligible association issuing them is fined",
    )
    tax_receipt_category: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description="The association's category as ticked on the CERFA, for example « Œuvre ou organisme d'intérêt général »",
    )
    tax_receipt_purpose: str | None = Field(
        None,
        min_length=1,
        max_length=500,
        description="The association's purpose (objet), printed on its tax receipts",
    )
    tax_receipt_signatory_name: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description="Who signs the tax receipts (usually the president or the treasurer)",
    )
    tax_receipt_signatory_role: str | None = Field(
        None,
        min_length=1,
        max_length=100,
        description="The signatory's role, for example « Président »",
    )
    # Set by POST/DELETE /settings/signature.
    tax_receipt_signature_path: str | None = Field(
        None,
        max_length=255,
        description="The signatory's signature, printed on tax receipts. Uploaded on its own route",
    )
    invoice_draft_retention_months: int = Field(
        12,
        ge=1,
        le=120,
        description="Invoice drafts never issued are deleted this many months (30 days each) after they were created",
    )
    billing_contact_retention_months: int = Field(
        36,
        ge=1,
        le=120,
        description="A billing contact is deleted this many months (30 days each) after it was last invoiced, or created if never. Its issued invoices keep its details",
    )
    newsletter_delivery_retention_months: int = Field(
        12,
        ge=1,
        le=60,
        description="Who received a newsletter (one row per recipient) is deleted this many months (30 days each) after sending. The newsletter keeps its counts",
    )


# Keys the PUT body can't set: another route writes them.
INTERNAL = frozenset({"association_logo_path", "tax_receipt_signature_path"})


def _bounds(name: str) -> tuple[Any, Any]:
    lo = hi = None
    for m in AppSettings.model_fields[name].metadata:
        if isinstance(m, Ge):
            lo = m.ge
        elif isinstance(m, Le):
            hi = m.le
    return lo, hi


class SettingInfo(BaseModel):
    default: Any
    min: Any
    max: Any
    # For text: the longest value accepted.
    max_length: int | None = None
    description: str
    # Set on its own route, not by PUT /settings/.
    read_only: bool = False


def settings_info() -> dict[str, SettingInfo]:
    info = {}
    for name, field in AppSettings.model_fields.items():
        lo, hi = _bounds(name)
        max_length = next(
            (m.max_length for m in field.metadata if isinstance(m, MaxLen)), None
        )
        info[name] = SettingInfo(
            default=field.default,
            min=lo,
            max=hi,
            max_length=max_length,
            description=field.description or "",
            read_only=name in INTERNAL,
        )
    return info


def _optional(field: FieldInfo) -> tuple[Any, FieldInfo]:
    """The field, defaulting to None and accepting it, with all its constraints."""
    copy = FieldInfo.merge_field_infos(field, default=None)
    annotation = field.annotation
    return (annotation if type(None) in get_args(annotation) else annotation | None), copy


# The PUT body: every key optional. A key left out is unchanged; `null` resets
# it to its default.
SettingsUpdate = create_model(
    "SettingsUpdate",
    __config__=ConfigDict(extra="forbid", strict=True),
    **{
        name: _optional(field)
        for name, field in AppSettings.model_fields.items()
        if name not in INTERNAL
    },
)


async def load_settings(session: AsyncSession) -> AppSettings:
    """The current settings: stored values over the defaults.

    A stored value the bounds no longer accept (they were tightened, or the row
    was edited by hand) falls back to its default rather than breaking its users.
    """
    from app.db.models import Setting

    rows = (await session.execute(select(Setting.key, Setting.value))).all()
    values = {}
    for key, value in rows:
        if key not in AppSettings.model_fields:
            continue  # a key from a newer or removed feature
        try:
            AppSettings.model_validate({key: value})
        except ValidationError:
            log.warning("Setting %s holds an invalid value, using its default", key)
            continue
        values[key] = value
    return AppSettings.model_validate(values)


async def save_settings(
    session: AsyncSession, changes: dict[str, Any], changed_by: int
) -> AppSettings:
    """Apply `changes` (already validated by `SettingsUpdate`) and commit.

    `None` resets a key to its default by deleting its row.
    """
    from app.db.models import Setting

    now = datetime.now(timezone.utc)
    for key, value in changes.items():
        row = await session.get(Setting, key)
        if value is None:
            if row is not None:
                await session.delete(row)
        elif row is None:
            session.add(
                Setting(key=key, value=value, updated_at=now, updated_by=changed_by)
            )
        else:
            row.value, row.updated_at, row.updated_by = value, now, changed_by
    await session.commit()
    if changes:
        log.info("User %d changed settings: %s", changed_by, ", ".join(sorted(changes)))
    return await load_settings(session)


@export_section("settings_changed")
async def _export_settings_changed(session: AsyncSession, user) -> list[dict]:
    """The settings whose current value this user (an admin) set."""
    from app.db.models import Setting

    rows = (
        await session.execute(
            select(Setting.key, Setting.updated_at)
            .where(Setting.updated_by == user.id)
            .order_by(Setting.key)
        )
    ).all()
    return [{"key": k, "updated_at": at.isoformat()} for k, at in rows]


@erasure_step("settings")
async def _erase_settings_author(session: AsyncSession, user) -> None:
    # The values are the association's and stay; only the author goes.
    from app.db.models import Setting

    await session.execute(
        update(Setting).where(Setting.updated_by == user.id).values(updated_by=None)
    )
