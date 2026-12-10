from datetime import datetime, timezone
from typing import List

from sqlalchemy import (
    Column,
    BigInteger,
    Date,
    Integer,
    UniqueConstraint,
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
    status = Column(
        Enum("pending", "active", name="newsletter_subscriber_status"), nullable=False
    )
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
    action = Column(
        Enum("opt_in", "opt_out", name="newsletter_consent_action"), nullable=False
    )
    # Which `NEWSLETTER_CONSENT_WORDING` text the person saw.
    wording_version = Column(Integer, nullable=False)
    source = Column(
        Enum(
            "invitation",
            "profile",
            "unsubscribe_link",
            "one_click",
            "public_form",
            "email_confirmation",
            "admin",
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
    # None: no limit on registrations.
    registrations_limits = Column(Integer, nullable=True)
    # Its picture, re-encoded without metadata, in the admin Nextcloud.
    photo_path = Column(String(512), nullable=True)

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
    # A paid event's ticket price (F11, #302); None when it is free.
    price = relationship(
        "EventPrice", uselist=False, lazy="selectin", cascade="all, delete-orphan"
    )
    # Ticket checkouts still open: each holds a seat until it is paid or expires.
    held_tickets = relationship(
        "Payment",
        primaryjoin="and_(Payment.event_id == Event.id, Payment.kind == 'ticket', "
        "Payment.status == 'pending')",
        viewonly=True,
        lazy="selectin",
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


class NotificationLink(Base):
    """Where clicking a notification leads (a frontend path such as `/?post=12`).

    A table of its own because `notifications` can't gain a column (no migrations).
    Written only by `core/notifications.py`; goes with its notification."""

    __tablename__ = "notification_links"

    notification_id = Column(
        Integer, ForeignKey("notifications.id", ondelete="CASCADE"), primary_key=True
    )
    url = Column(String(512), nullable=False)


Notification.link_row = relationship(
    NotificationLink, uselist=False, lazy="selectin", cascade="all, delete-orphan"
)
Notification.link = property(lambda self: self.link_row.url if self.link_row else None)


# --- Activity feed (F9) ---

post_audience_roles = Table(
    "post_audience_roles",
    Base.metadata,
    Column(
        "post_id", Integer, ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True
    ),
    Column(
        "role_id", Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    ),
)


class Post(Base):
    """A feed entry (F9): a written post, or an automatic entry for an event, a
    poll or a sent newsletter, which has no body and links to its object.

    `poll_id` and `newsletter_id` have no foreign key: their tables arrive with
    F8 and F5's sending, after this one, and `create_all` can't add a key to an
    existing table. Those features delete (poll) or detach (newsletter) their
    entries themselves. Purged `feed_post_retention_months` after creation.
    """

    __tablename__ = "posts"

    id = Column(Integer, primary_key=True)
    kind = Column(
        Enum("post", "event", "poll", "newsletter", name="post_kind"), nullable=False
    )
    # Null once the author's account is deleted: the post stays, shown as "Utilisateur supprimé".
    author_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title = Column(String(255), nullable=True)
    body_md = Column(Text, nullable=True)
    audience = Column(
        Enum("all", "roles", name="post_audience"), nullable=False, default="all"
    )
    pinned = Column(Boolean, nullable=False, default=False)
    comments_enabled = Column(Boolean, nullable=False, default=True)
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), nullable=True, index=True
    )
    poll_id = Column(Integer, nullable=True, index=True)
    newsletter_id = Column(Integer, nullable=True, index=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
    updated_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    edited_at = Column(DateTime, nullable=True)

    author = relationship("User", lazy="selectin")
    audience_roles = relationship(
        "Role", secondary=post_audience_roles, lazy="selectin"
    )
    images = relationship(
        "PostImage",
        order_by="PostImage.position",
        lazy="selectin",
        back_populates="post",
    )

    def __repr__(self) -> str:
        return f"<Post id={self.id} kind={self.kind}>"


class PostImage(Base):
    """An image of a post, re-encoded without metadata (`core/images.py`) and
    stored in the admin Nextcloud at `nc_path`.

    Uploaded before its post exists (the composer's draft), so `post_id` is null
    until the post is created; unattached uploads are swept after a day.
    """

    __tablename__ = "post_images"

    id = Column(Integer, primary_key=True)
    post_id = Column(
        Integer, ForeignKey("posts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    position = Column(Integer, nullable=False, default=0)
    # Who uploaded it, so only they can attach a draft image; null once their account is deleted.
    uploaded_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filename = Column(String(255), nullable=False)
    content_type = Column(String(32), nullable=False)
    size = Column(Integer, nullable=False)
    nc_path = Column(String(512), nullable=False, unique=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )

    post = relationship("Post", back_populates="images")


class PostComment(Base):
    """A flat, plain-text comment. Deleting keeps the row as "commentaire
    supprimé"; the body and revisions are purged after `deleted_content_retention_days`.
    """

    __tablename__ = "post_comments"

    id = Column(Integer, primary_key=True)
    post_id = Column(
        Integer, ForeignKey("posts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Null once a deleted comment is purged.
    body = Column(Text, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
    edited_at = Column(DateTime, nullable=True)
    deleted_at = Column(DateTime, nullable=True, index=True)
    deleted_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    author = relationship("User", foreign_keys=[author_id], lazy="selectin")


class PostCommentRevision(Base):
    """An earlier wording of an edited comment."""

    __tablename__ = "post_comment_revisions"

    id = Column(Integer, primary_key=True)
    comment_id = Column(
        Integer,
        ForeignKey("post_comments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    body = Column(Text, nullable=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class PostReaction(Base):
    __tablename__ = "post_reactions"

    post_id = Column(
        Integer, ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    emoji = Column(String(16), primary_key=True)


class PostNotification(Base):
    """The one notification a post's author gets for new comments, updated in
    place by `upsert_notification()` rather than one per comment."""

    __tablename__ = "post_notifications"

    post_id = Column(
        Integer, ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True
    )
    notification_id = Column(
        Integer, ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )


# --- Polls (F8) ---

poll_audience_roles = Table(
    "poll_audience_roles",
    Base.metadata,
    Column(
        "poll_id", Integer, ForeignKey("polls.id", ondelete="CASCADE"), primary_key=True
    ),
    Column(
        "role_id", Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    ),
)


class Poll(Base):
    """A poll (F8), in one of three privacy modes (`core/polls.py`).

    `voters_count` and `poll_option_counts` are frozen when it closes, so its
    results outlive the purge of individual votes and deleted accounts.
    """

    __tablename__ = "polls"

    id = Column(Integer, primary_key=True)
    # Null once the creator's account is deleted, or once the votes are purged.
    creator_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    question = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    mode = Column(
        Enum("public", "hidden", "anonymous", name="poll_mode"), nullable=False
    )
    max_choices = Column(Integer, nullable=False, default=1)
    # Whether voting again replaces the earlier choices. Always false for `anonymous`.
    allow_vote_change = Column(Boolean, nullable=False, default=True)
    results_visibility = Column(
        Enum("always", "after_vote", "after_close", name="poll_results_visibility"),
        nullable=False,
    )
    audience = Column(
        Enum("all", "roles", name="poll_audience"), nullable=False, default="all"
    )
    announce_in_feed = Column(Boolean, nullable=False, default=False)
    closes_at = Column(DateTime, nullable=True, index=True)
    closed_at = Column(DateTime, nullable=True, index=True)
    # How many people voted, frozen at closing.
    voters_count = Column(Integer, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )

    creator = relationship("User", lazy="selectin")
    audience_roles = relationship(
        "Role", secondary=poll_audience_roles, lazy="selectin"
    )
    options = relationship(
        "PollOption",
        order_by="PollOption.position",
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Poll id={self.id} mode={self.mode}>"


class PollOption(Base):
    __tablename__ = "poll_options"

    id = Column(Integer, primary_key=True)
    poll_id = Column(
        Integer, ForeignKey("polls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label = Column(String(255), nullable=False)
    position = Column(Integer, nullable=False, default=0)


class PollVote(Base):
    """Who chose what, in `public` and `hidden` polls only. Purged
    `poll_vote_retention_days` after closing."""

    __tablename__ = "poll_votes"

    poll_id = Column(
        Integer, ForeignKey("polls.id", ondelete="CASCADE"), primary_key=True
    )
    option_id = Column(
        Integer, ForeignKey("poll_options.id", ondelete="CASCADE"), primary_key=True
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    voted_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class PollParticipation(Base):
    """Who voted in an `anonymous` poll, and nothing else: no option, no time,
    no ID that reveals the order. Nothing links it to `poll_option_counts`."""

    __tablename__ = "poll_participations"

    poll_id = Column(
        Integer, ForeignKey("polls.id", ondelete="CASCADE"), primary_key=True
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )


class PollOptionCount(Base):
    """An option's tally: live for `anonymous` polls, frozen for every mode once closed."""

    __tablename__ = "poll_option_counts"

    option_id = Column(
        Integer, ForeignKey("poll_options.id", ondelete="CASCADE"), primary_key=True
    )
    count = Column(Integer, nullable=False, default=0)


# --- Messaging (F6) ---


class Conversation(Base):
    """A direct message, a group, an event chat or a role channel (F6, `core/messaging.py`).

    `direct_key` ("<min id>:<max id>") makes the database refuse a second DM
    between the same two people. An event chat outlives its event: when the
    event is deleted, `event_id` goes null and `archived_at` is set.
    """

    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True)
    kind = Column(
        Enum("direct", "group", "event", "role", name="conversation_kind"),
        nullable=False,
    )
    title = Column(String(255), nullable=True)
    direct_key = Column(String(32), nullable=True, unique=True)
    event_id = Column(
        Integer,
        ForeignKey("events.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )
    role_id = Column(
        Integer, ForeignKey("roles.id", ondelete="CASCADE"), nullable=True, unique=True
    )
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # Sorting by latest activity without scanning messages.
    last_message_at = Column(DateTime, nullable=True, index=True)
    # Read-only from then on; purged `archived_chat_retention_months` later.
    archived_at = Column(DateTime, nullable=True, index=True)

    role = relationship("Role", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Conversation id={self.id} kind={self.kind}>"


class ConversationMember(Base):
    """Who is in a conversation. For event chats and role channels the rows
    follow eligibility (registrants and event staff, role holders, admins)."""

    __tablename__ = "conversation_members"

    conversation_id = Column(
        Integer, ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    role = Column(
        Enum("owner", "member", name="conversation_member_role"),
        nullable=False,
        default="member",
    )
    joined_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # The newest message this member has read; unread = newer messages from others.
    last_read_message_id = Column(Integer, nullable=True)

    user = relationship("User", lazy="selectin")


class Message(Base):
    """A chat message. Deleting keeps the row as "message supprimé"; its body
    and revisions are purged after `deleted_content_retention_days`."""

    __tablename__ = "messages"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Null once the sender's account is deleted ("Utilisateur supprimé").
    sender_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Empty when the message only carries attachments; null once purged.
    body = Column(Text, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
    edited_at = Column(DateTime, nullable=True)
    deleted_at = Column(DateTime, nullable=True, index=True)
    deleted_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    sender = relationship("User", foreign_keys=[sender_id], lazy="selectin")
    attachments = relationship(
        "MessageAttachment",
        lazy="selectin",
        order_by="MessageAttachment.id",
        viewonly=True,
    )


class MessageRevision(Base):
    """An earlier wording of an edited message."""

    __tablename__ = "message_revisions"

    id = Column(Integer, primary_key=True)
    message_id = Column(
        Integer,
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    body = Column(Text, nullable=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class MessageAttachment(Base):
    """A file sent in a conversation, kept in the admin Nextcloud under
    `AssoCORE/Conversations/<conversation_id>/` and served by the API after its
    membership check. Uploaded before the message (`message_id` null): unsent
    uploads go after 24 h."""

    __tablename__ = "message_attachments"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    message_id = Column(
        Integer,
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    uploaded_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filename = Column(String(255), nullable=False)
    # Sniffed from the bytes, never taken from the client.
    content_type = Column(String(100), nullable=False)
    size = Column(Integer, nullable=False)
    nc_path = Column(String(512), nullable=False, unique=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )


class ConversationNotification(Base):
    """The notification a member was last sent for a conversation, so new
    messages update it ("3 new messages…") instead of adding another."""

    __tablename__ = "conversation_notifications"

    conversation_id = Column(
        Integer, ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    notification_id = Column(Integer, nullable=False)


class MessageFanout(QueueRowMixin, Base):
    """Offline notifications for a message in a conversation of more than
    `FANOUT_INLINE_MAX` members, sent by the worker rather than the request."""

    __tablename__ = "message_fanouts"

    id = Column(Integer, primary_key=True)
    message_id = Column(
        Integer,
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


class SharedFolder(Base):
    """A shared folder: a Nextcloud Team folder that roles reach (#250).

    The source of truth: core/shared_folders.py pushes it to Nextcloud's Team
    folders app. `nc_folder_id` stays null until Nextcloud has created it. The
    files themselves are the association's, kept in Nextcloud.
    """

    __tablename__ = "shared_folders"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)
    nc_folder_id = Column(Integer, unique=True, nullable=True)
    # Null: no quota of its own.
    quota_bytes = Column(BigInteger, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    roles = relationship(
        "SharedFolderRole",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="SharedFolderRole.role_id",
    )

    def __repr__(self) -> str:
        return f"<SharedFolder id={self.id} nc={self.nc_folder_id}>"


class SharedFolderRole(Base):
    """What one role may do in one shared folder."""

    __tablename__ = "shared_folder_roles"

    folder_id = Column(
        Integer,
        ForeignKey("shared_folders.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role_id = Column(
        Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission = Column(
        Enum("read", "write", "manage", name="shared_folder_permission"),
        nullable=False,
    )

    role = relationship("Role", lazy="selectin")


# --- Expenses and budgets (F12) ---


class ExpenseCategory(Base):
    """What an expense is for (Événements, Matériel…). A category with expenses
    can only be archived: the accounting records point at it."""

    __tablename__ = "expense_categories"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True)
    archived = Column(Boolean, nullable=False, default=False)


class Budget(Base):
    """The amount allocated to a category for one fiscal year (B0's naming)."""

    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("category_id", "fiscal_year"),)

    id = Column(Integer, primary_key=True)
    category_id = Column(
        Integer,
        ForeignKey("expense_categories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fiscal_year = Column(Integer, nullable=False, index=True)
    allocated_cents = Column(Integer, nullable=False)


class Expense(Base):
    """A purchase request (approved before spending, the association pays the
    supplier) or an expense claim (the requester paid and is reimbursed).

    `pending` → `approved` | `rejected` → `paid`; the requester may `cancel`
    while pending. Paid ones are accounting records, kept 10 years even after the
    requester's account goes: `beneficiary_name` is then the only trace of who
    was reimbursed. No bank details are ever stored (core/expenses.py).
    """

    __tablename__ = "expenses"

    id = Column(Integer, primary_key=True)
    kind = Column(
        Enum("purchase", "reimbursement", name="expense_kind"), nullable=False
    )
    requester_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Snapshot of who is reimbursed, taken when a claim is paid (or when its
    # requester's account is erased before then).
    beneficiary_name = Column(String(255), nullable=True)
    category_id = Column(
        Integer, ForeignKey("expense_categories.id"), nullable=False, index=True
    )
    title = Column(String(200), nullable=False)
    reason = Column(Text, nullable=False)
    amount_cents = Column(Integer, nullable=False)
    spent_on = Column(Date, nullable=True)
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    fiscal_year = Column(Integer, nullable=False, index=True)
    status = Column(
        Enum(
            "pending",
            "approved",
            "rejected",
            "paid",
            "canceled",
            name="expense_status",
        ),
        nullable=False,
        default="pending",
        index=True,
    )
    decided_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # When it was approved, rejected or canceled: the retention of closed requests counts from it.
    decided_at = Column(DateTime, nullable=True, index=True)
    decision_note = Column(Text, nullable=True)
    paid_at = Column(Date, nullable=True)
    payment_reference = Column(String(100), nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    requester = relationship("User", foreign_keys=[requester_id], lazy="selectin")
    decider = relationship("User", foreign_keys=[decided_by], lazy="selectin")
    category = relationship("ExpenseCategory", lazy="selectin")
    receipts = relationship(
        "ExpenseReceipt",
        order_by="ExpenseReceipt.id",
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Expense id={self.id} kind={self.kind} status={self.status}>"


class ExpenseReceipt(Base):
    """A receipt or supplier invoice, kept in the admin Nextcloud under
    `AssoCORE/Expenses/<fiscal_year>/<expense_id>/`: it must outlive its
    requester, and members have no personal space. Photos are re-encoded
    (no EXIF), PDFs kept as uploaded."""

    __tablename__ = "expense_receipts"

    id = Column(Integer, primary_key=True)
    expense_id = Column(
        Integer,
        ForeignKey("expenses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filename = Column(String(255), nullable=False)
    # Sniffed from the bytes, never taken from the client.
    content_type = Column(String(100), nullable=False)
    size = Column(Integer, nullable=False)
    nc_path = Column(String(512), nullable=False, unique=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


# --- Payments (F11) ---


class Payment(Base):
    """Money received: dues, a ticket, a donation, a payment request or an
    invoice, by card through Stripe or recorded by hand (cash, cheque, transfer).

    `core/payments.py` is the only writer of `status` and the only code that
    turns a succeeded payment into its effect (`fulfil()`). Succeeded payments
    are accounting records, kept `accounting_retention_years` after their fiscal
    year: once the payer's account is gone, `payer_name` says who paid.

    `plan_id` and `request_id` have no foreign key: their tables arrive with dues
    (#292) and payment requests (#310), and `create_all` can't add a key to an
    existing table. Those features detach their payments themselves.
    """

    __tablename__ = "payments"

    id = Column(Integer, primary_key=True)
    kind = Column(
        Enum("dues", "ticket", "donation", "request", "invoice", name="payment_kind"),
        nullable=False,
        index=True,
    )
    method = Column(
        Enum("stripe", "cash", "cheque", "transfer", name="payment_method"),
        nullable=False,
    )
    status = Column(
        Enum(
            "pending",
            "succeeded",
            "failed",
            "canceled",
            "refunded",
            "partially_refunded",
            name="payment_status",
        ),
        nullable=False,
        default="pending",
        index=True,
    )
    amount_cents = Column(Integer, nullable=False)
    refunded_cents = Column(Integer, nullable=False, default=0)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Public payers (donations, public links) leave these instead of an account.
    payer_name = Column(String(255), nullable=True)
    payer_email = Column(String(255), nullable=True)
    # A snapshot ("Billet — Gala 2026"): the event may be deleted, the record stays readable.
    description = Column(String(255), nullable=False)
    plan_id = Column(Integer, nullable=True, index=True)
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    request_id = Column(Integer, nullable=True, index=True)
    stripe_checkout_session_id = Column(String(255), nullable=True, unique=True)
    stripe_payment_intent_id = Column(String(255), nullable=True, index=True)
    stripe_invoice_id = Column(String(255), nullable=True, unique=True)
    recorded_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    note = Column(Text, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
    paid_at = Column(DateTime, nullable=True, index=True)
    # A pending checkout that hasn't been paid by then is canceled.
    expires_at = Column(DateTime, nullable=True, index=True)
    # Set once fulfil() has applied its effect, so it never applies twice.
    fulfilled_at = Column(DateTime, nullable=True)
    # The fiscal year of `paid_at`, set when it succeeds (B0).
    fiscal_year = Column(Integer, nullable=True, index=True)

    user = relationship("User", foreign_keys=[user_id], lazy="selectin")

    def __repr__(self) -> str:
        return f"<Payment id={self.id} kind={self.kind} status={self.status}>"


class StripeEvent(Base):
    """Webhook events already processed: Stripe delivers at least once."""

    __tablename__ = "stripe_events"

    id = Column(String(255), primary_key=True)
    type = Column(String(100), nullable=False)
    processed_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )


# --- Inventory and loans (F13) ---


class InventoryItem(Base):
    """Something the association owns. `quantity` is what it owns, changed only
    by a movement; what is available (`quantity` − reserved − out on loan) is
    computed from the loans, never stored (core/inventory.py)."""

    __tablename__ = "inventory_items"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False, index=True)
    description = Column(Text, nullable=True)
    kind = Column(
        Enum("consumable", "equipment", name="inventory_kind"), nullable=False
    )
    location = Column(String(200), nullable=True, index=True)
    unit = Column(String(50), nullable=False, default="unité")
    quantity = Column(Integer, nullable=False, default=0)
    low_stock_threshold = Column(Integer, nullable=True)
    # Set when the low-stock alert went out; cleared once stock is back above the threshold.
    low_stock_alerted = Column(Boolean, nullable=False, default=False)
    loanable = Column(Boolean, nullable=False, default=False)
    responsible_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    photo_path = Column(String(512), nullable=True)
    archived = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    responsible = relationship("User", lazy="selectin")


class InventoryMovement(Base):
    """A change to what the association owns, explaining every quantity.
    Lending isn't one: it doesn't change what is owned."""

    __tablename__ = "inventory_movements"

    id = Column(Integer, primary_key=True)
    item_id = Column(
        Integer,
        ForeignKey("inventory_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Who recorded it; null after `inventory_movement_author_retention_months`.
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    delta = Column(Integer, nullable=False)
    reason = Column(
        Enum("purchase", "use", "loss", "adjustment", "move", name="inventory_reason"),
        nullable=False,
    )
    note = Column(Text, nullable=True)
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The paid expense (F12) that bought it, for a purchase.
    expense_id = Column(
        Integer,
        ForeignKey("expenses.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )

    user = relationship("User", lazy="selectin")


class InventoryLoan(Base):
    """A loan of equipment: `requested` → `approved` (reserved) | `rejected` →
    `out` → `returned` (or `lost` when nothing came back); the borrower cancels
    while requested or approved. Who borrowed is detached
    `loan_retention_months` after it closes."""

    __tablename__ = "inventory_loans"

    id = Column(Integer, primary_key=True)
    item_id = Column(
        Integer,
        ForeignKey("inventory_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    borrower_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Someone without an account (a loan recorded by a manager), or the snapshot
    # kept while an open loan outlives its borrower's account.
    borrower_name = Column(String(255), nullable=True)
    # True for that snapshot: it goes when the loan closes, while an outside
    # borrower's name stays until `loan_retention_months` after.
    borrower_erased = Column(Boolean, nullable=False, default=False)
    quantity = Column(Integer, nullable=False)
    status = Column(
        Enum(
            "requested",
            "approved",
            "rejected",
            "canceled",
            "out",
            "returned",
            "lost",
            name="inventory_loan_status",
        ),
        nullable=False,
        default="requested",
        index=True,
    )
    from_date = Column(Date, nullable=False)
    due_at = Column(Date, nullable=False, index=True)
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    requested_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    decided_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)
    handed_out_at = Column(DateTime, nullable=True)
    handed_out_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    returned_at = Column(DateTime, nullable=True)
    returned_quantity = Column(Integer, nullable=True)
    condition_note = Column(Text, nullable=True)
    # When it was rejected, canceled, returned or lost: retention counts from it.
    closed_at = Column(DateTime, nullable=True, index=True)
    # The day-before reminder and the overdue notice, each sent once.
    reminded_at = Column(DateTime, nullable=True)
    overdue_notified_at = Column(DateTime, nullable=True)

    item = relationship("InventoryItem", lazy="selectin")
    borrower = relationship("User", foreign_keys=[borrower_id], lazy="selectin")


class MembershipPlan(Base):
    """What a member can pay as dues (F11, #292). A `fiscal_year` plan ends with
    the fiscal year it is paid in; a `rolling` one lasts `rolling_count`
    × `rolling_interval` from the payment. Used plans are archived, not deleted.

    The Stripe Product and recurring Price are created on the first subscription
    (`core/dues.py` `recurring_price()`). Prices are immutable: changing what a
    subscription bills clears them, and the next subscription gets new ones while
    existing subscriptions keep theirs.
    """

    __tablename__ = "membership_plans"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    amount_cents = Column(Integer, nullable=False)
    billing = Column(
        Enum("one_off", "subscription", "both", name="plan_billing"), nullable=False
    )
    period = Column(Enum("fiscal_year", "rolling", name="plan_period"), nullable=False)
    rolling_interval = Column(
        Enum("month", "year", name="plan_interval"), nullable=True
    )
    rolling_count = Column(Integer, nullable=True)
    stripe_product_id = Column(String(255), nullable=True)
    stripe_recurring_price_id = Column(String(255), nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class Membership(Base):
    """One paid membership period: "up to date" is a row covering today. Made only
    by the `dues` payment kind's `apply`, and removed by its `undo` on a full refund."""

    __tablename__ = "memberships"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id = Column(
        Integer,
        ForeignKey("membership_plans.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Both included.
    valid_from = Column(Date, nullable=False)
    valid_until = Column(Date, nullable=False, index=True)
    payment_id = Column(
        Integer,
        ForeignKey("payments.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )
    subscription_id = Column(
        Integer,
        ForeignKey("subscriptions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The renewal reminder was sent (one-off dues only).
    reminded_at = Column(DateTime, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    plan = relationship("MembershipPlan", lazy="selectin")


class Subscription(Base):
    """A member's Stripe subscription to a plan, kept in step by the
    `customer.subscription.*` webhooks.

    It exists from the Checkout that starts it (`incomplete`, found again by
    `stripe_checkout_session_id`) so the webhook never has to trust metadata.
    A fiscal-year plan's first year is a one-off payment that saves the card;
    once paid, the subscription is created anchored to the next fiscal-year start.
    """

    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id = Column(
        Integer,
        ForeignKey("membership_plans.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    stripe_checkout_session_id = Column(String(255), nullable=True, unique=True)
    stripe_subscription_id = Column(String(255), nullable=True, unique=True)
    # Stripe's status (active, past_due, canceled…), or `incomplete` before it exists.
    status = Column(String(32), nullable=False, default="incomplete", index=True)
    current_period_end = Column(DateTime, nullable=True)
    cancel_at_period_end = Column(Boolean, nullable=False, default=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    ended_at = Column(DateTime, nullable=True, index=True)

    plan = relationship("MembershipPlan", lazy="selectin")


class StripeCustomer(Base):
    """The Stripe Customer created for a member on their first need (subscriptions
    and the Customer Portal require one). Stripe holds their email and card."""

    __tablename__ = "stripe_customers"

    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    customer_id = Column(String(255), nullable=False, unique=True)


class StripeCustomerDeletion(Base):
    """A deleted account's Stripe Customer, still to delete at Stripe (which also
    cancels its subscriptions). Erasure queues it, since it can't wait on Stripe;
    no row links it to the person any more."""

    __tablename__ = "stripe_customer_deletions"

    customer_id = Column(String(255), primary_key=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    attempts = Column(Integer, nullable=False, default=0)


class FormerMemberWarning(Base):
    """A former member was told their account will be deleted. `last_valid_until`
    is when their time without a membership started when warned: their last
    period's end, or, if they never had one, their `membership_clocks` start. A
    renewal since then voids the warning."""

    __tablename__ = "former_member_warnings"

    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    last_valid_until = Column(Date, nullable=False)
    warned_at = Column(DateTime, nullable=False)


class EventPrice(Base):
    """A paid event's ticket price, one for everyone (#302). A table of its own:
    `events` can't gain a column. No row: the event is free."""

    __tablename__ = "event_prices"

    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    amount_cents = Column(Integer, nullable=False)


class PaymentRefund(QueueRowMixin, Base):
    """A card payment that bought nothing (a ticket for a cancelled event, a
    second payment for the same thing), to refund through Stripe: one call each,
    retried by the worker (`core/refunds.py`). The row goes once the refund is made."""

    __tablename__ = "payment_refunds"

    id = Column(Integer, primary_key=True)
    payment_id = Column(
        Integer,
        ForeignKey("payments.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )


class PaymentRequest(Base):
    """Money the treasurer asks for (#310): from chosen members (`members`, with
    `payment_request_targets`) or from anyone with its link (`public`). Who paid is
    derived from `payments` (`kind='request'`), never stored here. A null
    `amount_cents` lets the payer choose, within the global bounds."""

    __tablename__ = "payment_requests"

    id = Column(Integer, primary_key=True)
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    amount_cents = Column(Integer, nullable=True)
    audience = Column(
        Enum("members", "public", name="payment_request_audience"), nullable=False
    )
    public_token = Column(String(64), nullable=True, unique=True)
    active = Column(Boolean, nullable=False, default=True)
    expires_at = Column(DateTime, nullable=True)
    max_payments = Column(Integer, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # When it was deactivated; with `expires_at`, starts its retention.
    closed_at = Column(DateTime, nullable=True, index=True)


class PaymentRequestTarget(Base):
    """A member a `members` request is addressed to."""

    __tablename__ = "payment_request_targets"

    request_id = Column(
        Integer,
        ForeignKey("payment_requests.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )


class DonationMessage(Base):
    """The message a donor left with a donation (#307). Apart from the payment:
    it isn't an accounting record, and goes after `donation_message_retention_months`.
    """

    __tablename__ = "donation_messages"

    payment_id = Column(
        Integer, ForeignKey("payments.id", ondelete="CASCADE"), primary_key=True
    )
    message = Column(Text, nullable=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )


class MembershipClock(Base):
    """For an account holding only `member` that never had a membership: the day
    its time without one started counting (#400). Started by the daily dues purge
    once the association uses dues, so nobody's clock predates them; dropped once
    the account pays or gains another role. `users` has no creation date."""

    __tablename__ = "membership_clocks"

    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    since = Column(Date, nullable=False)


# ---------------------------------------------------------------------------
# Documents (F10): receipts, invoices, tax receipts, credit notes
# ---------------------------------------------------------------------------

DOCUMENT_TYPES = ("receipt", "invoice", "tax_receipt", "credit_note")


class Document(Base):
    """An accounting document (`core/documents.py`). Once issued it is numbered,
    its recipient, lines and the association's identity are copied into it
    (`snapshot`), and it is never edited or deleted until
    `accounting_retention_years` after its fiscal year. Drafts (third-party
    invoices, #316) have no number.

    `contact_id` (#316's billing contacts) and `request_id` (F11's payment
    requests) have no foreign key, like `payments.plan_id`.
    """

    __tablename__ = "documents"

    id = Column(Integer, primary_key=True)
    type = Column(
        Enum(*DOCUMENT_TYPES, name="document_type"), nullable=False, index=True
    )
    number = Column(String(20), nullable=True, unique=True)
    fiscal_year = Column(Integer, nullable=True, index=True)
    status = Column(
        Enum("draft", "issued", "paid", "canceled", name="document_status"),
        nullable=False,
        default="draft",
        index=True,
    )
    recipient_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    recipient_name = Column(String(255), nullable=False)
    recipient_address = Column(String(500), nullable=True)
    # Only for recipients without an account: account holders are written to at
    # their current address.
    recipient_email = Column(String(255), nullable=True)
    recipient_siret = Column(String(14), nullable=True)
    total_cents = Column(Integer, nullable=False, default=0)
    payment_id = Column(
        Integer,
        ForeignKey("payments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    request_id = Column(Integer, nullable=True, index=True)
    contact_id = Column(Integer, nullable=True, index=True)
    issued_at = Column(DateTime, nullable=True)
    due_at = Column(Date, nullable=True)
    paid_at = Column(DateTime, nullable=True)
    pdf_path = Column(String(255), nullable=True)
    sent_at = Column(DateTime, nullable=True)
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # A draft's last edit: an invoice draft is purged counting from it.
    updated_at = Column(DateTime, nullable=True)
    # What the PDF prints, frozen at issue: recipient, lines, association, mentions.
    snapshot = Column(JSON, nullable=True)

    lines = relationship(
        "DocumentLine",
        order_by="DocumentLine.position",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class DocumentLine(Base):
    __tablename__ = "document_lines"

    id = Column(Integer, primary_key=True)
    document_id = Column(
        Integer,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position = Column(Integer, nullable=False)
    label = Column(String(255), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    # Negative on a credit note.
    unit_cents = Column(Integer, nullable=False)


class DocumentCounter(Base):
    """The last number of each series (a type in a fiscal year), locked while a
    document is numbered so the series has no gap and no duplicate."""

    __tablename__ = "document_counters"

    type = Column(Enum(*DOCUMENT_TYPES, name="document_type"), primary_key=True)
    fiscal_year = Column(Integer, primary_key=True)
    last_number = Column(Integer, nullable=False, default=0)


class DocumentReference(Base):
    """A credit note and a document it corrects: a refunded donation's credit
    note corrects both its receipt and its tax receipt (#316)."""

    __tablename__ = "document_references"

    credit_note_id = Column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    document_id = Column(
        Integer,
        ForeignKey("documents.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )


class DocumentDelivery(QueueRowMixin, Base):
    """Rendering, storing and emailing an issued document, retried by the worker.
    The row goes once done; `send` is false when only the PDF is missing."""

    __tablename__ = "document_deliveries"

    id = Column(Integer, primary_key=True)
    document_id = Column(
        Integer,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    send = Column(Boolean, nullable=False, default=True)
    # Set while the association's identity is incomplete: the job waits for it,
    # and the admins are told once.
    waiting_since = Column(DateTime, nullable=True)


class BillingContact(Base):
    """A recipient of third-party invoices that isn't a user: a sponsor, a
    partner, a client (#316). Invoices copy its details when drafted, so editing
    or deleting it never changes an issued one."""

    __tablename__ = "billing_contacts"

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    address = Column(String(500), nullable=False)
    email = Column(String(255), nullable=True)
    siret = Column(String(14), nullable=True)
    vat_number = Column(String(20), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # Its last invoice's issue: starts its retention.
    last_invoiced_at = Column(DateTime, nullable=True)


class DonationTaxRequest(Base):
    """A donor asked for a tax receipt with their donation (#316): the postal
    address the CERFA needs, kept only until the receipt is issued (it then
    lives in the document) or the payment is abandoned."""

    __tablename__ = "donation_tax_requests"

    payment_id = Column(
        Integer, ForeignKey("payments.id", ondelete="CASCADE"), primary_key=True
    )
    address = Column(String(500), nullable=False)
    # Companies deduct under CGI art. 238 bis, individuals under art. 200.
    is_company = Column(Boolean, nullable=False, default=False)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )


# ---------------------------------------------------------------------------
# Newsletter writing and sending (F5, #261)
# ---------------------------------------------------------------------------


class Newsletter(Base):
    """A newsletter, from draft to sent (`core/newsletters.py`). Its recipients
    are resolved when sending starts; the counts are kept here, so purging the
    delivery rows never changes the stats."""

    __tablename__ = "newsletters"

    id = Column(Integer, primary_key=True)
    author_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subject = Column(String(255), nullable=False)
    body_md = Column(Text, nullable=False, default="")
    # {"members": bool, "event_ids": [int], "external": bool}
    audience = Column(JSON, nullable=False)
    status = Column(
        Enum(
            "draft",
            "scheduled",
            "sending",
            "sent",
            "canceled",
            "failed",
            name="newsletter_status",
        ),
        nullable=False,
        default="draft",
        index=True,
    )
    scheduled_at = Column(DateTime, nullable=True, index=True)
    sent_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    # When the last batch went out: the sending rate is counted from it.
    # Not before: set when the mail relay was unreachable, to wait before retrying.
    next_batch_at = Column(DateTime, nullable=True)
    recipients_count = Column(Integer, nullable=False, default=0)
    sent_count = Column(Integer, nullable=False, default=0)
    failed_count = Column(Integer, nullable=False, default=0)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class NewsletterImage(Base):
    """An image of a newsletter, re-encoded for mail (JPEG/PNG, no metadata),
    stored in the admin Nextcloud, referenced as `asset:<id>` in its Markdown and
    sent as an inline `cid:` part."""

    __tablename__ = "newsletter_images"

    id = Column(Integer, primary_key=True)
    newsletter_id = Column(
        Integer,
        ForeignKey("newsletters.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename = Column(String(255), nullable=False)
    content_type = Column(String(32), nullable=False)
    size = Column(Integer, nullable=False)
    nc_path = Column(String(512), nullable=False, unique=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class NewsletterDelivery(Base):
    """One recipient of a newsletter being sent. Purged
    `newsletter_delivery_retention_months` after it was created."""

    __tablename__ = "newsletter_deliveries"

    id = Column(Integer, primary_key=True)
    newsletter_id = Column(
        Integer,
        ForeignKey("newsletters.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subscriber_id = Column(
        Integer,
        ForeignKey("newsletter_subscribers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    email = Column(String(255), nullable=False)
    status = Column(
        Enum("pending", "sent", "failed", name="newsletter_delivery_status"),
        nullable=False,
        default="pending",
        index=True,
    )
    attempts = Column(Integer, nullable=False, default=0)
    # Claimed by a worker until then: another replica skips it meanwhile.
    locked_until = Column(DateTime, nullable=True)
    # The rate limit counts the deliveries tried in the last minute.
    last_attempt_at = Column(DateTime, nullable=True, index=True)
    # The exception's type only: an SMTP error can echo the address.
    error = Column(String(100), nullable=True)
    sent_at = Column(DateTime, nullable=True)
    created_at = Column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True
    )
