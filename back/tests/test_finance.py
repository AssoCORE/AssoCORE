"""Finance roles and fiscal year (B0, #270)."""

from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy import delete

from app.core import finance
from app.core.finance import (
    FiscalYearLocked,
    check_start_month_change,
    fiscal_year_bounds,
    fiscal_year_of,
)
from app.core.roles import DEFAULT_ROLES, FINANCE_ROLES, ROLE_STAFF, ROLE_TREASURER
from app.db.models import Setting
from app.db.seed import seed_roles
from tests.test_roles import _admin, _auth, _put_roles, _register_and_login


@pytest_asyncio.fixture(autouse=True)
async def _clean_settings(db_session):
    # The test database is shared: a stored start month would move other tests' years.
    yield
    await db_session.rollback()
    await db_session.execute(delete(Setting))
    await db_session.commit()


@pytest.fixture(autouse=True)
def documents_issued(monkeypatch):
    """Stands in for F10: the fiscal years in this set have an issued document.
    Autouse: other tests' payments issue real receipts in the shared database."""
    years: set[int] = set()

    async def check(session, year: int) -> bool:
        return year in years

    monkeypatch.setattr(finance, "_locks", [check])
    return years


# --- fiscal_year_of() and its bounds ---


@pytest.mark.parametrize(
    "day, start_month, year",
    [
        # September, the default: 2026 = Sept 2026 → Aug 2027.
        (date(2026, 9, 1), 9, 2026),
        (date(2026, 8, 31), 9, 2025),
        (date(2027, 8, 31), 9, 2026),
        (date(2026, 12, 31), 9, 2026),
        (date(2027, 1, 1), 9, 2026),
        # January: the calendar year.
        (date(2026, 1, 1), 1, 2026),
        (date(2026, 12, 31), 1, 2026),
        (date(2025, 12, 31), 1, 2025),
        # December: a year that is almost all the next calendar year.
        (date(2026, 11, 30), 12, 2025),
        (date(2026, 12, 1), 12, 2026),
    ],
)
def test_fiscal_year_of(day, start_month, year):
    assert fiscal_year_of(day, start_month) == year


@pytest.mark.parametrize(
    "year, start_month, start, end",
    [
        (2026, 9, date(2026, 9, 1), date(2027, 8, 31)),
        (2026, 1, date(2026, 1, 1), date(2026, 12, 31)),
        # Its last day is in a leap February.
        (2027, 3, date(2027, 3, 1), date(2028, 2, 29)),
    ],
)
def test_fiscal_year_bounds(year, start_month, start, end):
    fy = fiscal_year_bounds(year, start_month)
    assert (fy.year, fy.start, fy.end) == (year, start, end)
    assert fiscal_year_of(fy.start, start_month) == year
    assert fiscal_year_of(fy.end, start_month) == year


# --- GET /finance/fiscal-year ---


async def test_fiscal_year_route_uses_september_by_default(client):
    _, tokens = await _register_and_login(client, "fy_member")

    resp = await client.get(
        "/finance/fiscal-year", params={"date": "2027-03-15"}, headers=_auth(tokens)
    )

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"year": 2026, "start": "2026-09-01", "end": "2027-08-31"}


async def test_fiscal_year_route_follows_the_setting(client, db_session):
    _, admin = await _admin(client, db_session, "fy_admin")
    put = await client.put(
        "/settings/", json={"fiscal_year_start_month": 1}, headers=_auth(admin)
    )
    assert put.status_code == 200, put.text

    resp = await client.get(
        "/finance/fiscal-year", params={"date": "2027-03-15"}, headers=_auth(admin)
    )

    assert resp.json() == {"year": 2027, "start": "2027-01-01", "end": "2027-12-31"}


async def test_fiscal_year_route_defaults_to_today(client):
    _, tokens = await _register_and_login(client, "fy_today")

    resp = await client.get("/finance/fiscal-year", headers=_auth(tokens))

    body = resp.json()
    assert body["start"] <= date.today().isoformat() <= body["end"]


async def test_fiscal_year_route_requires_login(client):
    assert (await client.get("/finance/fiscal-year")).status_code in (401, 403)


# --- the start month and the documents lock ---


@pytest.mark.parametrize("month", [0, 13])
async def test_start_month_out_of_bounds(client, db_session, month):
    _, admin = await _admin(client, db_session, "fy_bounds")

    resp = await client.put(
        "/settings/", json={"fiscal_year_start_month": month}, headers=_auth(admin)
    )

    assert resp.status_code == 422


async def test_start_month_locked_once_a_document_is_issued(
    client, db_session, documents_issued
):
    _, admin = await _admin(client, db_session, "fy_locked")
    documents_issued.add(fiscal_year_of(date.today(), 9))

    resp = await client.put(
        "/settings/", json={"fiscal_year_start_month": 1}, headers=_auth(admin)
    )

    assert resp.status_code == 409, resp.text
    assert await db_session.get(Setting, "fiscal_year_start_month") is None
    # Other keys in the same request aren't saved either.
    resp = await client.put(
        "/settings/",
        json={"fiscal_year_start_month": 1, "reminder_retention_days": 7},
        headers=_auth(admin),
    )
    assert resp.status_code == 409
    assert await db_session.get(Setting, "reminder_retention_days") is None


async def test_unchanged_start_month_passes_the_lock(
    client, db_session, documents_issued
):
    _, admin = await _admin(client, db_session, "fy_same")
    documents_issued.add(fiscal_year_of(date.today(), 9))

    resp = await client.put(
        "/settings/",
        json={"fiscal_year_start_month": 9, "reminder_retention_days": 7},
        headers=_auth(admin),
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["values"]["reminder_retention_days"] == 7


async def test_reset_to_default_is_a_change_too(client, db_session, documents_issued):
    _, admin = await _admin(client, db_session, "fy_reset")
    await client.put(
        "/settings/", json={"fiscal_year_start_month": 1}, headers=_auth(admin)
    )
    documents_issued.add(fiscal_year_of(date.today(), 1))

    resp = await client.put(
        "/settings/", json={"fiscal_year_start_month": None}, headers=_auth(admin)
    )

    assert resp.status_code == 409


async def test_documents_in_a_past_year_dont_lock(db_session, documents_issued):
    documents_issued.add(fiscal_year_of(date.today(), 9) - 1)

    await check_start_month_change(db_session, 1)


async def test_lock_is_read_in_the_current_year_of_the_current_setting(
    db_session, documents_issued
):
    # Start month 9, today 2027-03-15: the current year is 2026, not 2027.
    documents_issued.add(2026)

    with pytest.raises(FiscalYearLocked) as e:
        await check_start_month_change(db_session, 1, today=date(2027, 3, 15))
    assert e.value.year == 2026


# --- the treasurer role ---


def test_finance_roles():
    assert set(FINANCE_ROLES) == {"treasurer", "admin"}
    assert ROLE_STAFF not in FINANCE_ROLES
    assert ROLE_TREASURER in DEFAULT_ROLES


async def test_seed_adds_treasurer_once(db_session):
    await seed_roles(db_session)
    await seed_roles(db_session)  # idempotent


async def test_admin_grants_treasurer_to_several_members(client, db_session):
    _, admin = await _admin(client, db_session, "fy_grantor")
    first, _ = await _register_and_login(client, "fy_treasurer")
    second, _ = await _register_and_login(client, "fy_treasurer")

    for user in (first, second):
        resp = await _put_roles(client, admin, user["id"], ["treasurer"])
        assert resp.status_code == 200, resp.text
        assert {r["name"] for r in resp.json()["roles"]} == {"member", "treasurer"}


async def test_treasurer_cannot_change_settings(client, db_session):
    _, admin = await _admin(client, db_session, "fy_grantor2")
    user, tokens = await _register_and_login(client, "fy_treas_settings")
    await _put_roles(client, admin, user["id"], ["treasurer"])

    resp = await client.put(
        "/settings/", json={"fiscal_year_start_month": 1}, headers=_auth(tokens)
    )

    assert resp.status_code == 403
