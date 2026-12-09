"""Settings (#199): `GET/PUT /settings/`, bounds, and the retention purges they drive."""

from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

from app.core import worker as worker_mod
from app.core.retention import (
    purge_notifications,
    purge_reminders,
    purge_settings_authors,
)
from app.core.settings import load_settings
from app.core.worker import Worker, utcnow
from app.db.models import Notification, Reminder, RoleChangeLog, Role, Setting, User
from tests.test_roles import _admin, _auth, _register_and_login


@pytest_asyncio.fixture(autouse=True)
async def _clean_settings(db_session):
    # The test database is shared: a stored value would change other tests' purges.
    yield
    await db_session.rollback()
    await db_session.execute(delete(Setting))
    await db_session.commit()


def _worker(db_session, *names):
    @asynccontextmanager
    async def factory():
        yield db_session

    # Fresh copies: a registered daily poller that found nothing would wait a day.
    return Worker(
        factory,
        pollers={n: replace(worker_mod._pollers[n], idle_since=None) for n in names},
    )


async def _user(db_session, username: str) -> User:
    user = User(
        name="S",
        firstname="S",
        username=username,
        password="x",
        mail=f"{username}@example.com",
    )
    db_session.add(user)
    await db_session.commit()
    return user


# --- the API ---


async def test_defaults_without_rows(client):
    _, tokens = await _register_and_login(client, "set_reader")

    resp = await client.get("/settings/", headers=_auth(tokens))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["values"] == {
        "notification_retention_months": 12,
        "reminder_retention_days": 30,
        "event_retention_months": 24,
        "invitation_retention_days": 30,
        "role_audit_retention_months": 24,
        "feed_post_retention_months": 24,
        "poll_vote_retention_days": 365,
        "message_retention_months": 24,
        "archived_chat_retention_months": 12,
        "deleted_content_retention_days": 30,
        "nc_trash_retention_days": 30,
        "nc_versions_retention_days": 30,
        "nc_activity_retention_days": 30,
        "nc_quota_member_mb": 0,
        "nc_quota_staff_mb": 2048,
        "nc_quota_communication_mb": 2048,
        "nc_quota_treasurer_mb": 2048,
        "nc_quota_admin_mb": 2048,
        "fiscal_year_start_month": 9,
        "expense_request_retention_months": 12,
        "payment_attempt_retention_days": 30,
        "loan_retention_months": 12,
        "inventory_movement_author_retention_months": 24,
        "dues_reminder_days": 14,
        "former_member_retention_months": 36,
        "payment_request_retention_months": 12,
        "donation_message_retention_months": 12,
        "accounting_retention_years": 10,
        "association_name": None,
        "association_address": None,
        "association_rna": None,
        "association_siret": None,
        "legal_vat_mention": "TVA non applicable, art. 293 B du CGI",
        "invoice_payment_terms": None,
        "bank_iban": None,
        "bank_bic": None,
        "association_logo_path": None,
        "tax_receipts_enabled": False,
        "tax_receipt_category": None,
        "tax_receipt_purpose": None,
        "tax_receipt_signatory_name": None,
        "tax_receipt_signatory_role": None,
        "tax_receipt_signature_path": None,
        "invoice_draft_retention_months": 12,
        "billing_contact_retention_months": 36,
        "newsletter_delivery_retention_months": 12,
    }
    info = body["info"]["reminder_retention_days"]
    assert (info["default"], info["min"], info["max"]) == (30, 1, 3650)
    assert info["description"]


async def test_settings_require_login(client):
    assert (await client.get("/settings/")).status_code in (401, 403)


async def test_admin_changes_one_key_and_others_keep_theirs(client, db_session):
    admin, tokens = await _admin(client, db_session, "set_admin")

    resp = await client.put(
        "/settings/", json={"reminder_retention_days": 7}, headers=_auth(tokens)
    )

    assert resp.status_code == 200, resp.text
    values = resp.json()["values"]
    assert values["reminder_retention_days"] == 7
    assert values["notification_retention_months"] == 12
    row = await db_session.get(Setting, "reminder_retention_days")
    await db_session.refresh(row)
    assert (row.value, row.updated_by) == (7, admin["id"])
    # Readable by everyone afterwards.
    _, member = await _register_and_login(client, "set_after")
    got = await client.get("/settings/", headers=_auth(member))
    assert got.json()["values"]["reminder_retention_days"] == 7


async def test_null_resets_to_the_default(client, db_session):
    _, tokens = await _admin(client, db_session, "set_reset")
    await client.put(
        "/settings/", json={"reminder_retention_days": 7}, headers=_auth(tokens)
    )

    resp = await client.put(
        "/settings/", json={"reminder_retention_days": None}, headers=_auth(tokens)
    )

    assert resp.json()["values"]["reminder_retention_days"] == 30
    count = (
        await db_session.execute(select(func.count()).select_from(Setting))
    ).scalar_one()
    assert count == 0


async def test_member_cannot_change_settings(client, db_session):
    _, tokens = await _register_and_login(client, "set_member")

    resp = await client.put(
        "/settings/", json={"reminder_retention_days": 7}, headers=_auth(tokens)
    )

    assert resp.status_code == 403
    assert await db_session.get(Setting, "reminder_retention_days") is None


@pytest.mark.parametrize(
    "body",
    [
        {"reminder_retention_days": 0},  # below the minimum
        {"notification_retention_months": 121},  # above the maximum
        {"reminder_retention_days": "7"},  # strings aren't numbers
        {"reminder_retention_days": True},
        {"reminder_retention_days": 7.5},
        {"unknown_key": 1},
        {"association_siret": "1234"},  # 14 digits
        {"association_rna": "123456789"},  # W and 9 digits
        {"association_name": "x" * 201},  # max_length carries over to PUT
        {"association_name": ""},
        {"association_logo_path": "AssoCORE/x.png"},  # set by /settings/logo only
    ],
)
async def test_out_of_bounds_and_unknown_values_are_refused(client, db_session, body):
    _, tokens = await _admin(client, db_session, "set_bounds")

    resp = await client.put("/settings/", json=body, headers=_auth(tokens))

    assert resp.status_code == 422, resp.text
    count = (
        await db_session.execute(select(func.count()).select_from(Setting))
    ).scalar_one()
    assert count == 0


async def test_an_invalid_stored_value_falls_back_to_its_default(db_session):
    db_session.add_all(
        [
            Setting(key="reminder_retention_days", value=0),
            Setting(key="notification_retention_months", value=6),
            Setting(key="from_a_future_feature", value="x"),
        ]
    )
    await db_session.commit()

    settings = await load_settings(db_session)

    assert settings.reminder_retention_days == 30
    assert settings.notification_retention_months == 6


# --- GDPR: the author of a change ---


async def test_export_and_erasure_of_the_author(client, db_session):
    admin, tokens = await _admin(client, db_session, "set_author")
    await _admin(
        client, db_session, "set_other_admin"
    )  # so the first isn't the last admin
    await client.put(
        "/settings/", json={"reminder_retention_days": 9}, headers=_auth(tokens)
    )

    export = (await client.get("/user/me/export", headers=_auth(tokens))).json()
    assert [s["key"] for s in export["settings_changed"]] == ["reminder_retention_days"]

    assert (await client.delete("/user/me", headers=_auth(tokens))).status_code in (
        200,
        204,
    )

    row = await db_session.get(Setting, "reminder_retention_days")
    await db_session.refresh(row)
    assert (row.value, row.updated_by) == (9, None)


async def test_the_author_is_forgotten_after_the_audit_retention(db_session):
    user = await _user(db_session, "set_old_author")
    now = utcnow()
    db_session.add_all(
        [
            Setting(
                key="reminder_retention_days",
                value=9,
                updated_by=user.id,
                updated_at=now - timedelta(days=30 * 24 + 1),
            ),
            Setting(
                key="notification_retention_months",
                value=6,
                updated_by=user.id,
                updated_at=now - timedelta(days=30 * 24 - 1),
            ),
        ]
    )
    await db_session.commit()

    assert await purge_settings_authors(db_session, months=24, now=now) == 1

    rows = dict(
        (await db_session.execute(select(Setting.key, Setting.updated_by))).all()
    )
    assert rows == {
        "reminder_retention_days": None,
        "notification_retention_months": user.id,
    }


# --- the purges ---


async def test_notifications_are_purged_after_their_retention(db_session):
    user = await _user(db_session, "set_notif")
    now = utcnow()
    db_session.add_all(
        [
            Notification(
                user_id=user.id, message="old", date=now - timedelta(days=30 * 12 + 1)
            ),
            Notification(
                user_id=user.id,
                message="recent",
                date=now - timedelta(days=30 * 12 - 1),
            ),
        ]
    )
    await db_session.commit()

    assert await purge_notifications(db_session, months=12, now=now) == 1

    left = (
        (
            await db_session.execute(
                select(Notification.message).where(Notification.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert left == ["recent"]


async def test_reminders_are_purged_days_after_their_date(db_session):
    user = await _user(db_session, "set_remind")
    now = utcnow()
    db_session.add_all(
        [
            Reminder(user_id=user.id, title="old", date=now - timedelta(days=31)),
            Reminder(user_id=user.id, title="recent", date=now - timedelta(days=29)),
            Reminder(user_id=user.id, title="future", date=now + timedelta(days=5)),
        ]
    )
    await db_session.commit()

    assert await purge_reminders(db_session, days=30, now=now) == 1

    left = (
        (
            await db_session.execute(
                select(Reminder.title).where(Reminder.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert sorted(left) == ["future", "recent"]


async def test_the_daily_purges_read_the_settings(db_session):
    """A changed setting applies at the next run: 2 days keeps a 3-day-old
    reminder by default (30) but purges it once set."""
    user = await _user(db_session, "set_daily")
    now = utcnow()
    db_session.add(
        Reminder(user_id=user.id, title="3 days ago", date=now - timedelta(days=3))
    )
    db_session.add(
        Notification(user_id=user.id, message="2 months", date=now - timedelta(days=61))
    )
    await db_session.commit()
    names = ("purge_reminders", "purge_notifications")
    for name in names:
        assert worker_mod._pollers[name].every == timedelta(days=1)

    await _worker(db_session, *names).run_once()
    assert (
        len(
            (
                await db_session.execute(
                    select(Reminder).where(Reminder.user_id == user.id)
                )
            ).all()
        )
        == 1
    )

    db_session.add_all(
        [
            Setting(key="reminder_retention_days", value=2),
            Setting(key="notification_retention_months", value=1),
        ]
    )
    await db_session.commit()
    await _worker(db_session, *names).run_once()

    assert (
        await db_session.execute(select(Reminder).where(Reminder.user_id == user.id))
    ).first() is None
    assert (
        await db_session.execute(
            select(Notification).where(Notification.user_id == user.id)
        )
    ).first() is None


async def test_the_role_history_purge_reads_its_setting(db_session):
    user = await _user(db_session, "set_roles_purge")
    role_id = (
        await db_session.execute(select(Role.id).where(Role.name == "staff"))
    ).scalar_one()
    db_session.add(
        RoleChangeLog(
            user_id=user.id,
            role_id=role_id,
            action="grant",
            created_at=utcnow() - timedelta(days=45),
        )
    )
    db_session.add(Setting(key="role_audit_retention_months", value=1))
    await db_session.commit()

    await _worker(db_session, "purge_role_history").run_once()

    left = (
        await db_session.execute(
            select(RoleChangeLog).where(RoleChangeLog.user_id == user.id)
        )
    ).first()
    assert left is None


async def test_nextcloud_reads_its_retention_without_credentials(client, db_session):
    # Nextcloud's cron pulls these (#380): no login, and a change shows at once.
    resp = await client.get("/public/nextcloud/retention")
    assert resp.status_code == 200
    assert resp.json() == {"trash_days": 30, "versions_days": 30, "activity_days": 30}

    _, tokens = await _admin(client, db_session, "nc_ret_admin")
    changed = await client.put(
        "/settings/",
        json={"nc_trash_retention_days": 7, "nc_activity_retention_days": 90},
        headers=_auth(tokens),
    )
    assert changed.status_code == 200, changed.text
    resp = await client.get("/public/nextcloud/retention")
    assert resp.json() == {"trash_days": 7, "versions_days": 30, "activity_days": 90}


async def test_nextcloud_retention_is_bounded(client, db_session):
    _, tokens = await _admin(client, db_session, "nc_bound_admin")
    for value in (0, 366):
        resp = await client.put(
            "/settings/",
            json={"nc_versions_retention_days": value},
            headers=_auth(tokens),
        )
        assert resp.status_code == 422, value


# --- the association's identity (F10) ---


async def test_identity_is_set_and_reset(client, db_session):
    _, tokens = await _admin(client, db_session, "set_identity")
    body = {
        "association_name": "Les Amis",
        "association_address": "1 rue de la Paix\n75002 Paris",
        "association_rna": "W751234567",
        "association_siret": "12345678901234",
        "bank_iban": "FR76 3000 6000 0112 3456 7890 189",
        "bank_bic": "AGRIFRPP",
        "legal_vat_mention": "TVA non applicable",
    }
    resp = await client.put("/settings/", json=body, headers=_auth(tokens))
    assert resp.status_code == 200, resp.text
    values = resp.json()["values"]
    assert {k: values[k] for k in body} == body
    info = resp.json()["info"]
    assert info["association_name"]["max_length"] == 200
    assert info["association_logo_path"]["read_only"] is True

    resp = await client.put(
        "/settings/", json={"legal_vat_mention": None}, headers=_auth(tokens)
    )
    assert resp.json()["values"]["legal_vat_mention"] == (
        "TVA non applicable, art. 293 B du CGI"
    )


@pytest.fixture
def files(monkeypatch):
    from app.core import app_files

    store: dict[str, bytes] = {}

    async def put(path, data):
        store[path] = data

    async def get(path):
        return store[path]

    async def remove(path):
        store.pop(path, None)

    for name, fn in (("put", put), ("get", get), ("remove", remove)):
        monkeypatch.setattr(app_files, name, fn)
    return store


def _png(color="red") -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 20), color).save(out, "PNG")
    return out.getvalue()


async def test_the_logo_is_uploaded_replaced_and_removed(client, db_session, files):
    _, tokens = await _admin(client, db_session, "set_logo")
    _, member = await _register_and_login(client, "set_logo_member")
    assert (await client.get("/settings/logo", headers=_auth(member))).status_code == 404

    resp = await client.post(
        "/settings/logo",
        files={"file": ("logo.png", _png(), "image/png")},
        headers=_auth(tokens),
    )
    assert resp.status_code == 200, resp.text
    first = resp.json()["values"]["association_logo_path"]
    assert first.startswith("AssoCORE/Branding/") and list(files) == [first]
    got = await client.get("/settings/logo", headers=_auth(member))
    assert got.status_code == 200 and got.content == files[first]

    resp = await client.post(
        "/settings/logo",
        files={"file": ("logo.png", _png("blue"), "image/png")},
        headers=_auth(tokens),
    )
    second = resp.json()["values"]["association_logo_path"]
    assert list(files) == [second] != [first]

    resp = await client.delete("/settings/logo", headers=_auth(tokens))
    assert resp.json()["values"]["association_logo_path"] is None
    assert files == {}


async def test_only_admins_upload_a_logo_and_only_images(client, db_session, files):
    _, member = await _register_and_login(client, "set_logo_m2")
    resp = await client.post(
        "/settings/logo",
        files={"file": ("logo.png", _png(), "image/png")},
        headers=_auth(member),
    )
    assert resp.status_code == 403
    _, tokens = await _admin(client, db_session, "set_logo_a2")
    resp = await client.post(
        "/settings/logo",
        files={"file": ("logo.png", b"not an image", "image/png")},
        headers=_auth(tokens),
    )
    assert resp.status_code == 422
    assert files == {}
