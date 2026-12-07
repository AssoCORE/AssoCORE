"""Schemas for the settings routes. The keys themselves are declared in `core/settings.py`."""

from pydantic import BaseModel

from app.core.settings import AppSettings, SettingInfo


class SettingsOut(BaseModel):
    values: AppSettings
    # Per key: its default, bounds and meaning, for the admin settings page.
    info: dict[str, SettingInfo]


class NextcloudRetention(BaseModel):
    """What Nextcloud writes into its config.php (#380)."""

    trash_days: int
    versions_days: int
    activity_days: int
