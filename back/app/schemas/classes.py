import re
from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    StringConstraints,
    Field,
    field_validator,
)

PasswordStr = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=8,
        max_length=50,
        pattern=re.compile(
            r"^(?=.*?[A-Z])(?=.*?[a-z])(?=.*?[0-9])(?=.*?[#?!@$%^&*-]).{8,}$"
        ),
    ),
]


class BaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Pagination ---

T = TypeVar("T")

# Query-parameter bounds, shared by every paginated endpoint so a caller can
# rely on the same limits everywhere.
MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50


class Page(BaseSchema, Generic[T]):
    """A slice of a collection.

    `total` is the number of rows matching the filters *before* limit/offset,
    which is what a client needs to render page counts — without it the only
    way to know whether more exists is to keep requesting pages.
    """

    items: list[T]
    total: int
    limit: int
    offset: int


# --- Auth ---


class LoginRequest(BaseSchema):
    username: str
    password: str


class Token(BaseSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds until access_token expires


class RefreshRequest(BaseSchema):
    refresh_token: str


class LogoutRequest(BaseSchema):
    # Optional: without it only the current access token is revoked, and other devices in the
    # same session keep working until their refresh token expires.
    refresh_token: str | None = None


# --- Role ---


class RoleOut(BaseSchema):
    id: int
    name: str


# --- Notification ---


class NotificationOut(BaseSchema):
    id: int
    date: datetime
    message: str
    from_id: int | None
    read: bool
    # Where clicking it leads, a frontend path (`/?post=12`), when it has one.
    link: str | None = None


class NotificationCreate(BaseSchema):
    user_id: int
    message: str = Field(..., min_length=1, max_length=2000)


class NotificationBroadcast(BaseSchema):
    message: str = Field(..., min_length=1, max_length=2000)
    # None targets every user; otherwise only holders of this role.
    role: str | None = None


class NotificationSent(BaseSchema):
    sent: int


# --- Reminder ---


class ReminderCreate(BaseSchema):
    date: datetime
    title: str
    description: str | None = None


class ReminderOut(BaseSchema):
    id: int
    date: datetime
    title: str
    description: str | None


# --- User ---


class UserCreate(BaseSchema):
    name: str
    firstname: str
    username: str
    password: PasswordStr
    mail: EmailStr
    phone: str | None = Field(default=None, pattern=r"^\+?[1-9]\d{1,14}$")
    birth_date: datetime | None = None


class UserUpdate(BaseSchema):
    name: str | None = None
    firstname: str | None = None
    username: str | None = None
    mail: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=r"^\+?[1-9]\d{1,14}$")
    birth_date: datetime | None = None
    password: PasswordStr | None = None


class UserOut(BaseSchema):
    id: int
    name: str
    firstname: str
    username: str
    mail: str
    phone: str | None
    birth_date: datetime | None
    roles: list[RoleOut] = Field(default_factory=list)
    # No notifications or reminders: /user/me is read on every page, and the
    # admin's GET /user/{id} must not expose a member's private reminders.
    # Both have their own paginated endpoints under /user/notification/ and
    # /user/reminder/.


# --- Nextcloud account linking ---


class NcLinkInit(BaseSchema):
    login_url: str  # open in a browser to approve
    handle: (
        str  # opaque server-side reference; the real poll token never leaves the API
    )
    expires_in: int


class NcLinkPoll(BaseSchema):
    status: str  # "pending" | "linked"
    nc_username: str | None = None


class NcLinkStatus(BaseSchema):
    linked: bool
    nc_username: str | None = None
    linked_at: datetime | None = None


# --- Storage ---


class FileNode(BaseSchema):
    name: str
    path: str
    is_dir: bool
    size: int
    mime_type: str
    last_modified: datetime
    etag: str
    file_id: str
    # A shared folder, or something someone shared: not the user's own space (#250).
    shared: bool = False
    # False in a read-only shared folder: no upload, rename or delete.
    can_write: bool = True


class FolderCreate(BaseSchema):
    path: str


class MoveRequest(BaseSchema):
    src: str
    dst: str
    overwrite: bool = False


class CopyRequest(BaseSchema):
    src: str
    dst: str
    overwrite: bool = False


SharedFolderName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        # One folder name at the root of everyone's space: no path.
        pattern=r"^[^/\\]+$",
    ),
]


class SharedFolderGrant(BaseSchema):
    role: str
    permission: Literal["read", "write", "manage"]


class SharedFolderIn(BaseSchema):
    name: SharedFolderName
    # Null: no quota of its own. Counted apart from members' personal space.
    quota_bytes: int | None = Field(default=None, ge=0)
    roles: list[SharedFolderGrant] = []

    @field_validator("name")
    @classmethod
    def _not_a_dot_name(cls, name: str):
        if name in (".", ".."):
            raise ValueError("not a folder name")
        return name

    @field_validator("roles")
    @classmethod
    def _one_grant_per_role(cls, roles: list[SharedFolderGrant]):
        if len({g.role for g in roles}) != len(roles):
            raise ValueError("one permission per role")
        return roles


class SharedFolderOut(BaseSchema):
    id: int
    name: str
    quota_bytes: int | None
    roles: list[SharedFolderGrant]
    # False until Nextcloud has created it (the sync runs every 10 minutes).
    in_nextcloud: bool
    created_at: datetime


class OfficeOpenRequest(BaseSchema):
    path: str


class OfficeNewRequest(BaseSchema):
    # The folder, relative to the user's root; "" is the root.
    dir: str = ""
    # Without its extension, which Nextcloud Office's settings choose.
    name: str = Field(..., min_length=1, max_length=200)
    kind: Literal["document", "spreadsheet", "presentation"]


class OfficeEmbed(BaseSchema):
    """Open the editor in an iframe: post `access_token` and `access_token_ttl` as a
    form to `url_src` with `WOPISrc=<wopi_src>` in its query (#248)."""

    mode: Literal["embed"] = "embed"
    url_src: str
    wopi_src: str
    access_token: str
    # Collabora's form field: when the token expires, in milliseconds since the epoch.
    access_token_ttl: int


class OfficeTab(BaseSchema):
    """Fallback: a single-use link to open in a new tab, valid until `expires_at`."""

    mode: Literal["tab"] = "tab"
    url: str
    expires_at: datetime


# --- Event ---


class EventCreate(BaseSchema):
    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    start_date: datetime
    end_date: datetime
    # None: no limit.
    registrations_limits: int | None = Field(None, gt=0)

    @field_validator("end_date")
    @classmethod
    def end_after_start(cls, v, info):
        start = info.data.get("start_date")
        if start and v <= start:
            raise ValueError("end_date must be after start_date")
        return v


class EventUpdate(BaseSchema):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None
    registrations_limits: int | None = Field(default=None, gt=0)


# --- Password reset ---


class ForgotPasswordRequest(BaseSchema):
    mail: EmailStr


class ResetPasswordRequest(BaseSchema):
    token: str
    password: PasswordStr
