from datetime import datetime, timezone
from typing import List

from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Boolean,
    Enum,
    Text,
    Table,
    ForeignKey,
    JSON,
)
from sqlalchemy.orm import relationship

from app.core.worker import QueueRowMixin

from .database import Base


# Association tables
user_roles = Table(
    "user_roles",
    Base.metadata,
    Column(
        "user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    ),
    Column(
        "role_id", Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    ),
)

event_registrations = Table(
    "event_registrations",
    Base.metadata,
    Column(
        "event_id",
        Integer,
        ForeignKey("events.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    ),
)

event_staff = Table(
    "event_staff",
    Base.metadata,
    Column(
        "event_id",
        Integer,
        ForeignKey("events.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    ),
)

event_attendances = Table(
    "event_attendances",
    Base.metadata,
    Column(
        "event_id",
        Integer,
        ForeignKey("events.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    ),
)


class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True)
    name = Column(String(128), unique=True, nullable=False)

    def __repr__(self) -> str:
        return f"<Role id={self.id} name={self.name!r}>"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    name = Column(String(128), nullable=False)
    firstname = Column(String(128), nullable=False)
    username = Column(String(128), unique=True, nullable=False, index=True)
    password = Column(String(255), nullable=False)
    mail = Column(String(255), unique=True, nullable=False, index=True)
    phone = Column(String(16), nullable=True)
    birth_date = Column(DateTime, nullable=True)

    # relationships
    roles = relationship("Role", secondary=user_roles, backref="users")
    notifications = relationship(
        "Notification", back_populates="owner", cascade="all, delete-orphan"
    )
    reminders = relationship(
        "Reminder", back_populates="owner", cascade="all, delete-orphan"
    )

    # No delete cascade: deleting an account must not delete the events it
    # created, nor everyone's registrations to them. SQLAlchemy sets creator_id
    # to NULL instead (the column is ON DELETE SET NULL too).
    created_events = relationship("Event", back_populates="creator")
    registered_events = relationship(
        "Event", secondary=event_registrations, back_populates="registered_users"
    )
    staff_events = relationship("Event", secondary=event_staff, back_populates="staff")
    attended_events = relationship(
        "Event", secondary=event_attendances, back_populates="attendees"
    )

    # lazy="selectin" on the relationship itself, not just at the call site: storage.py reads
    # this on every request, and async SQLAlchemy raises MissingGreenlet on a lazy load.
    nc_account = relationship(
        "NextcloudAccount",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} username={self.username!r}>"


class NextcloudAccount(Base):
    """Link between an AssoCORE user and a Nextcloud account.

    A separate table rather than columns on `users`: `metadata.create_all` creates missing
    tables but never adds missing columns, so extending `users` would silently no-op against
    an existing database.
    """

    __tablename__ = "nextcloud_accounts"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    # May differ from User.username when the user links a pre-existing Nextcloud account.
    nc_username = Column(String(128), nullable=False)
    # Fernet ciphertext of a Nextcloud app password. Null means fall back to the password
    # derived from SECRET_KEY. Never exposed through a response model.
    app_password_enc = Column(String(512), nullable=True)
    linked_at = Column(DateTime, nullable=True)
    # Last successful credential probe; throttles the self-heal check at login.
    checked_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="nc_account")

    def __repr__(self) -> str:
        return f"<NextcloudAccount user_id={self.user_id} nc_username={self.nc_username!r}>"


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    date = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    message = Column(Text, nullable=False)
    from_id = Column(Integer, nullable=True)
    read = Column(Boolean, default=False, nullable=False)

    owner = relationship("User", back_populates="notifications")

    def __repr__(self) -> str:
        return f"<Notification id={self.id} user_id={self.user_id}>"


class Reminder(Base):
    __tablename__ = "reminders"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    date = Column(DateTime, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    owner = relationship("User", back_populates="reminders")

    def __repr__(self) -> str:
        return f"<Reminder id={self.id} user_id={self.user_id} title={self.title!r}>"


class RoleChangeLog(Base):
    """Audit log of role grants and revocations (GDPR art. 32: who gave whom admin).

    Written only by `core/roles.py` `set_roles()`. Kept for the
    `role_audit_retention_months` setting; on erasure the user's own rows are deleted and
    `changed_by` is nulled on rows they authored (`erase_role_history()`).
    """

    __tablename__ = "role_changes"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_id = Column(
        Integer, ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
    )
    action = Column(Enum("grant", "revoke", name="role_change_action"), nullable=False)
    # Who made the change; null once their account is deleted, or for the system.
    changed_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    role = relationship("Role")

    def __repr__(self) -> str:
        return (
            f"<RoleChangeLog id={self.id} user_id={self.user_id} "
            f"role_id={self.role_id} action={self.action}>"
        )


class Setting(Base):
    """One association-wide setting (`core/settings.py` declares the keys, their
    defaults and bounds). Key/value rather than one typed row: `create_all` never
    adds a column, so a typed row could never gain the settings later features need.
    A key without a row has its default."""

    __tablename__ = "settings"

    key = Column(String(64), primary_key=True)
    value = Column(JSON, nullable=False)
    updated_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # The admin who last changed it; null once their account is deleted.
    updated_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    def __repr__(self) -> str:
        return f"<Setting key={self.key!r}>"


class Invitation(Base):
    """An invitation to create an account (A2): the only way in besides an admin.

    The token is stored only as its SHA-256 hash. The row is deleted when the
    invitation is accepted, and expired or revoked ones after the
    `invitation_retention_days` setting (`core/invitations.py`).
    """

    __tablename__ = "invitations"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), nullable=False, index=True)
    # Null once the inviter's account is deleted.
    invited_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Roles granted on acceptance on top of `member`.
    roles = Column(JSON, nullable=False, default=list)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    inviter = relationship("User", foreign_keys=[invited_by], lazy="selectin")

    def __repr__(self) -> str:
        return f"<Invitation id={self.id}>"


class NewsletterSubscriber(Base):
    """Someone without an account who subscribed to the newsletter (F5, double opt-in).

    `pending` until they confirm by email; unconfirmed rows are purged after
    `PENDING_DAYS`. Unsubscribing deletes the row and its consents.
    """

    __tablename__ = "newsletter_subscribers"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), nullable=False, unique=True)
    name = Column(String(128), nullable=True)
    status = Column(Enum("pending", "active", name="newsletter_subscriber_status"), nullable=False)
    confirm_token_hash = Column(String(64), nullable=True, unique=True)
    # When the current confirmation link was sent: it is valid 48 hours.
    confirm_sent_at = Column(DateTime, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    confirmed_at = Column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<NewsletterSubscriber id={self.id} status={self.status}>"


class NewsletterConsent(Base):
    """Append-only log of newsletter opt-ins and opt-outs: the proof of consent
    GDPR art. 7(1) requires. A person's current status is their latest row.
    Exactly one of `user_id` / `subscriber_id` is set. No IP is stored."""

    __tablename__ = "newsletter_consents"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    subscriber_id = Column(
        Integer,
        ForeignKey("newsletter_subscribers.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    action = Column(Enum("opt_in", "opt_out", name="newsletter_consent_action"), nullable=False)
    # Which `NEWSLETTER_CONSENT_WORDING` text the person saw.
    wording_version = Column(Integer, nullable=False)
    source = Column(
        Enum(
            "invitation", "profile", "unsubscribe_link", "one_click", "public_form",
            "email_confirmation", "admin",
            name="newsletter_consent_source",
        ),
        nullable=False,
    )
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    def __repr__(self) -> str:
        return f"<NewsletterConsent id={self.id} action={self.action}>"


class Event(Base):
    __tablename__ = "events"

    id = Column(Integer, primary_key=True)
    creator_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    start_date = Column(DateTime, nullable=False)
    end_date = Column(DateTime, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    registrations_limits = Column(Integer, nullable=False)

    creator = relationship("User", back_populates="created_events")
    registered_users = relationship(
        "User", secondary=event_registrations, back_populates="registered_events"
    )
    staff = relationship("User", secondary=event_staff, back_populates="staff_events")
    attendees = relationship(
        "User", secondary=event_attendances, back_populates="attended_events"
    )
    # Counts kept after the retention purge; None until then.
    stats = relationship(
        "EventStats", uselist=False, lazy="selectin", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Event id={self.id} title={self.title!r}>"


class EventStats(Base):
    """What remains of an event's registrations and attendance once they are
    past `event_retention_months` (GDPR): the counts, without the people."""

    __tablename__ = "event_stats"

    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    registered = Column(Integer, nullable=False, default=0)
    attended = Column(Integer, nullable=False, default=0)


class NextcloudJob(QueueRowMixin, Base):
    """Nextcloud work the background worker retries until it succeeds.

    `provision` and `update` act on a live account (`user_id` set; the row goes
    with the account when it is deleted). `delete` outlives the account: it
    keeps only the Nextcloud login to delete, and the row is removed as soon as
    the deletion succeeds. See core/nextcloud_jobs.py.
    """

    __tablename__ = "nextcloud_jobs"

    id = Column(Integer, primary_key=True)
    action = Column(String(16), nullable=False)  # provision | update | delete
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    nc_username = Column(String(128), nullable=False)

    def __repr__(self) -> str:
        return f"<NextcloudJob id={self.id} action={self.action} status={self.status}>"
