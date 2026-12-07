"""#374: the backend changes only the Nextcloud accounts it created, never the
Nextcloud admin's, and no member gets the admin's login."""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from nc_py_api._exceptions import NextcloudException

from app.core import nextcloud
from app.core.nextcloud import (
    ASSOCORE_GROUP,
    ensure_nc_account,
    provision_nc_user,
    warn_if_admin_login_reserved,
)
from tests.helpers import register


@pytest.fixture(autouse=True)
def nc_admin_login(monkeypatch):
    monkeypatch.setenv("NEXTCLOUD_ADMIN_USER", "nc-admin")


def _clients(existing_groups):
    """A user client whose login fails, and an admin client for which the
    account already exists, in `existing_groups`."""
    user_nc = MagicMock()
    user_nc.perform_login = AsyncMock(return_value=False)
    admin_nc = MagicMock()
    admin_nc.perform_login = AsyncMock(return_value=True)
    admin_nc.users_groups.create = AsyncMock()
    admin_nc.users.create = AsyncMock(side_effect=NextcloudException(102, "exists"))
    admin_nc.users.edit = AsyncMock()
    admin_nc.users.get_user = AsyncMock(
        return_value=SimpleNamespace(groups=existing_groups)
    )
    return user_nc, admin_nc


async def _ensure(login, user_nc, admin_nc):
    with (
        patch.object(nextcloud, "get_async_user_nc", return_value=user_nc),
        patch.object(nextcloud, "get_async_admin_nc", return_value=admin_nc),
    ):
        return await ensure_nc_account(login, user_id=1)


async def test_a_drifted_password_is_repaired_on_an_assocore_account():
    user_nc, admin_nc = _clients([ASSOCORE_GROUP])
    assert await _ensure("ada", user_nc, admin_nc) is True
    admin_nc.users.edit.assert_awaited_once()


@pytest.mark.parametrize("groups", [[], ["staff"], [ASSOCORE_GROUP, "admin"]])
async def test_someone_elses_account_is_never_reset(groups):
    user_nc, admin_nc = _clients(groups)
    assert await _ensure("ada", user_nc, admin_nc) is False
    admin_nc.users.edit.assert_not_awaited()


async def test_the_nextcloud_admin_login_is_never_touched():
    user_nc, admin_nc = _clients([ASSOCORE_GROUP])
    assert await _ensure("NC-Admin", user_nc, admin_nc) is False
    user_nc.perform_login.assert_not_awaited()
    admin_nc.users.create.assert_not_awaited()
    admin_nc.users.edit.assert_not_awaited()


def test_new_accounts_join_the_assocore_group():
    admin_nc = MagicMock()
    with patch.object(nextcloud, "get_admin_nc", return_value=admin_nc):
        provision_nc_user("ada", "ada@example.com", "Ada L")
        provision_nc_user("nc-admin")
    admin_nc.users_groups.create.assert_called_with(ASSOCORE_GROUP)
    admin_nc.users.create.assert_called_once()
    assert admin_nc.users.create.call_args.kwargs["groups"] == [ASSOCORE_GROUP]


async def test_no_member_gets_the_nextcloud_admin_login(client):
    resp = await register(
        client,
        {
            "name": "Mallory",
            "firstname": "M",
            "username": "nc-admin",
            "password": "Test@1234!",
            "mail": "mallory374@example.com",
        },
    )
    assert resp.status_code == 409, resp.text


def test_startup_reports_an_admin_username_collision(monkeypatch, caplog):
    monkeypatch.setenv("ADMIN_USERNAME", "nc-admin")
    with caplog.at_level(logging.ERROR):
        warn_if_admin_login_reserved()
    assert "ADMIN_USERNAME" in caplog.text
