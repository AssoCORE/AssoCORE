import asyncio
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials
from jwt import ExpiredSignatureError, InvalidTokenError
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.dependencies import (
    bearer,
    get_current_user,
    require_admin,
    require_roles,
)
from app.core.crypto import decrypt_secret
from app.core.mail import FRONTEND_URL, send_mail
from app.core.notifications import notify, notify_role
from app.core.realtime import publish, user_channel
from app.core.nextcloud import get_admin_nc
from app.core.nextcloud import (
    NC_PROBE_INTERVAL_HOURS,
    SELF_HEAL_ENABLED,
    ensure_nc_account,
    provision_nc_user,
)
from app.core.erasure import erase_user
from app.core.export import export_section
from app.core.nextcloud_jobs import PROVISION, UPDATE, enqueue, nc_login_of
from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_STAFF
from app.core.security import (
    REFRESH,
    REFRESH_TOKEN_EXPIRE_DAYS,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.core.pagination import limit_param, offset_param, paginate
from app.core.rate_limit import limiter
from app.core.tokens import (
    PASSWORD_RESET_EXPIRE_MINUTES,
    RedisUnavailable,
    TokenStore,
    get_token_store,
    hash_reset_token,
)
from app.db.database import get_session
from app.db.models import NextcloudAccount, Notification, Reminder, Role, User

log = logging.getLogger(__name__)
from app.schemas.classes import (
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    NotificationBroadcast,
    NotificationCreate,
    NotificationOut,
    NotificationSent,
    Page,
    RefreshRequest,
    ReminderCreate,
    ReminderOut,
    ResetPasswordRequest,
    Token,
    UserCreate,
    UserOut,
    UserUpdate,
)

router = APIRouter(prefix="/user", tags=["user"])


def _user_q():
    return select(User).options(
        selectinload(User.roles),
    )


def _deletable_user_q():
    """Load every relationship SQLAlchemy touches while cascading a user delete.

    `session.delete()` walks each cascading collection to emit the child deletes; on an async
    session an unloaded collection means a lazy load, which raises MissingGreenlet.
    """
    return select(User).options(
        selectinload(User.roles),
        selectinload(User.notifications),
        selectinload(User.reminders),
        selectinload(User.created_events),
        selectinload(User.registered_events),
        selectinload(User.staff_events),
        selectinload(User.attended_events),
    )


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
)
AUTH_BACKEND_DOWN = HTTPException(
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    detail="Authentication backend unavailable",
)


def _expires_in(expires_at: datetime) -> int:
    return max(int((expires_at - datetime.now(timezone.utc)).total_seconds()), 0)


async def _issue_pair(
    user_id: int,
    store: TokenStore,
    family: str | None = None,
    refresh_expires_at: datetime | None = None,
) -> Token:
    access = create_access_token(user_id)
    refresh = create_refresh_token(
        user_id, family=family, expires_at=refresh_expires_at
    )
    await store.store_refresh(refresh.jti, user_id, refresh.family, refresh.expires_at)
    return Token(
        access_token=access.token,
        refresh_token=refresh.token,
        expires_in=_expires_in(access.expires_at),
    )


async def _sync_nc_account(user: User, session: AsyncSession) -> None:
    """Best-effort: confirm the user's Nextcloud account works, provisioning it if missing.

    Never raises. A login must not fail because Nextcloud is unreachable.
    """
    if not SELF_HEAL_ENABLED:
        return

    account = user.nc_account
    now = datetime.now(timezone.utc)
    if account is not None and account.checked_at is not None:
        checked_at = account.checked_at
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=timezone.utc)
        if now - checked_at < timedelta(hours=NC_PROBE_INTERVAL_HOURS):
            return

    app_password = None
    if account is not None and account.app_password_enc:
        app_password = decrypt_secret(account.app_password_enc)

    try:
        ok = await ensure_nc_account(
            account.nc_username if account else user.username,
            email=user.mail,
            display_name=f"{user.firstname} {user.name}",
            app_password=app_password,
            user_id=user.id,
        )
    except Exception as e:
        log.warning(
            "Nextcloud account check failed for user %d (%s)", user.id, type(e).__name__
        )
        return

    if not ok:
        return

    if account is None:
        account = NextcloudAccount(user_id=user.id, nc_username=user.username)
        session.add(account)
    account.checked_at = now
    await session.commit()


@router.post(
    "/login", response_model=Token, summary="Authenticate and get a token pair"
)
@limiter.limit("5/minute")
async def login(
    request: Request,
    body: LoginRequest,
    session: AsyncSession = Depends(get_session),
    store: TokenStore = Depends(get_token_store),
):
    result = await session.execute(select(User).where(User.username == body.username))
    user = result.scalars().first()
    if not user or not verify_password(body.password, user.password):
        raise UNAUTHORIZED

    await _sync_nc_account(user, session)

    try:
        return await _issue_pair(user.id, store)
    except RedisUnavailable:
        raise AUTH_BACKEND_DOWN


@router.post(
    "/refresh", response_model=Token, summary="Exchange a refresh token for a new pair"
)
async def refresh(body: RefreshRequest, store: TokenStore = Depends(get_token_store)):
    """Rotate a refresh token.

    Takes no Authorization header — the access token is expected to have expired, which is
    the whole reason the client is here.
    """
    try:
        payload = decode_token(body.refresh_token, expected_type=REFRESH)
    except (ExpiredSignatureError, InvalidTokenError):
        raise UNAUTHORIZED

    jti = payload["jti"]
    family = payload.get("fam")
    if not family:
        raise UNAUTHORIZED

    try:
        if await store.is_family_dead(family):
            raise UNAUTHORIZED
        result = await store.consume_refresh(jti)

        if result.status == "GRACE":
            # A concurrent request already rotated this token; hand back the same pair so N
            # racing tabs converge on one session instead of tripping reuse detection.
            access_payload = decode_token(result.next_access)
            return Token(
                access_token=result.next_access,
                refresh_token=result.next_refresh,
                expires_in=_expires_in(
                    datetime.fromtimestamp(access_payload["exp"], tz=timezone.utc)
                ),
            )

        if result.status == "PENDING":
            # Consumed microseconds ago by a request still in flight.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Refresh in progress, retry",
                headers={"Retry-After": "1"},
            )

        if result.status != "OK":
            log.warning(
                "Refresh token reuse detected (family %s) — revoking the family", family
            )
            await store.kill_family(family, REFRESH_TOKEN_EXPIRE_DAYS * 86400)
            raise UNAUTHORIZED

        pair = await _issue_pair(
            result.user_id,
            store,
            family=result.family,
            refresh_expires_at=result.expires_at,
        )
        await store.cache_replacement(jti, pair.access_token, pair.refresh_token)
        return pair
    except RedisUnavailable:
        # The refresh token exists only in redis, so we cannot verify it. Fail closed.
        raise AUTH_BACKEND_DOWN


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the current access token and end the session",
)
async def logout(
    body: LogoutRequest | None = None,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    _: User = Depends(get_current_user),
    store: TokenStore = Depends(get_token_store),
):
    payload = decode_token(credentials.credentials)
    try:
        await store.revoke_access(
            payload["jti"], datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        )
        if body and body.refresh_token:
            try:
                refresh_payload = decode_token(
                    body.refresh_token, expected_type=REFRESH
                )
            except (ExpiredSignatureError, InvalidTokenError):
                return
            family = refresh_payload.get("fam")
            if family:
                # Kill the whole family, not just this token — that is what "log out" means.
                await store.kill_family(family, REFRESH_TOKEN_EXPIRE_DAYS * 86400)
    except RedisUnavailable:
        # Reporting a successful logout when nothing was revoked would be a lie.
        raise AUTH_BACKEND_DOWN


@router.post(
    "/logout/all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke all active sessions for the current user (logout everywhere)",
)
async def logout_all(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    current_user: User = Depends(get_current_user),
    store: TokenStore = Depends(get_token_store),
):
    payload = decode_token(credentials.credentials)
    try:
        await store.revoke_access(
            payload["jti"], datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        )
        await store.kill_user_sessions(
            current_user.id, REFRESH_TOKEN_EXPIRE_DAYS * 86400
        )
    except RedisUnavailable:
        raise AUTH_BACKEND_DOWN


@router.post(
    "/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request a password-reset email",
)
@limiter.limit("5/minute")
async def forgot_password(
    request: Request,
    body: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    store: TokenStore = Depends(get_token_store),
):
    """Always 202, and just as fast for an unknown address: anything else would let
    an attacker enumerate accounts. The token and the email are handled after the
    response, so a known address costs no extra time before it.
    """
    result = await session.execute(select(User).where(User.mail == str(body.mail)))
    user = result.scalars().first()
    if user:
        background_tasks.add_task(
            _send_password_reset, store, user.id, user.firstname, user.mail
        )


async def _send_password_reset(
    store: TokenStore, user_id: int, firstname: str, mail: str
) -> None:
    """Issue a reset token and email its link. Runs after the 202 is sent."""
    token = secrets.token_urlsafe(32)
    try:
        await store.store_pwreset(hash_reset_token(token), user_id)
    except RedisUnavailable:
        # Fail closed: a link to a token we couldn't store would never work.
        log.error("Redis unavailable: no password reset issued for user %d", user_id)
        return

    reset_link = f"{FRONTEND_URL}/reset-password?token={token}"
    body_text = (
        f"Hi {firstname},\n\n"
        f"Someone requested a password reset for your AssoCORE account.\n\n"
        f"Click the link below to set a new password "
        f"(valid for {PASSWORD_RESET_EXPIRE_MINUTES} minutes):\n"
        f"{reset_link}\n\n"
        f"If you did not request this, you can safely ignore this email.\n\n"
        f"— AssoCORE"
    )
    sent = await send_mail(
        to=mail,
        subject="Reset your AssoCORE password",
        body=body_text,
        purpose="password reset",
    )
    if not sent:
        log.error("Password-reset email for user %d was not delivered", user_id)


@router.post(
    "/password/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Consume a reset token and change the password",
)
async def reset_password(
    body: ResetPasswordRequest,
    session: AsyncSession = Depends(get_session),
    store: TokenStore = Depends(get_token_store),
):
    token_hash = hash_reset_token(body.token)
    try:
        user_id = await store.consume_pwreset(token_hash)
    except RedisUnavailable:
        raise AUTH_BACKEND_DOWN

    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token",
        )

    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token",
        )

    user.password = hash_password(body.password)
    await session.commit()

    # Kill every active session — someone resetting a compromised password must not
    # leave the attacker's refresh tokens alive.
    try:
        await store.kill_user_sessions(user_id, REFRESH_TOKEN_EXPIRE_DAYS * 86400)
    except RedisUnavailable:
        raise AUTH_BACKEND_DOWN

    # Notify after commit — per the notifications module contract.
    await notify(session, user_id, "Your password was changed.")


# ---------------------------------------------------------------------------
# User CRUD
# ---------------------------------------------------------------------------


@router.post(
    "/",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
)
async def create_user(body: UserCreate, session: AsyncSession = Depends(get_session)):
    clash = await session.execute(
        select(User).where(
            (User.username == body.username) | (User.mail == str(body.mail))
        )
    )
    if clash.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email already taken",
        )

    member = (
        (await session.execute(select(Role).where(Role.name == ROLE_MEMBER)))
        .scalars()
        .first()
    )

    user = User(
        name=body.name,
        firstname=body.firstname,
        username=body.username,
        password=hash_password(body.password),
        mail=str(body.mail),
        phone=body.phone,
        birth_date=body.birth_date,
        # Assigned before add() — on a transient object this initialises the collection
        # without a round-trip; appending after commit would lazy-load and blow up.
        roles=[member] if member else [],
        # The row every account has from the start: storage, erasure and the
        # reconcile job all read the Nextcloud login from it.
        nc_account=NextcloudAccount(nc_username=body.username),
    )
    session.add(user)
    await session.commit()

    # Provision the matching Nextcloud account now, so the user can use their files
    # at once. When Nextcloud is down, the worker retries until it succeeds.
    try:
        await asyncio.to_thread(
            provision_nc_user,
            body.username,
            str(body.mail),
            f"{body.firstname} {body.name}",
        )
        user.nc_account.checked_at = datetime.now(timezone.utc)
    except Exception as e:
        log.warning(
            "Nextcloud provisioning for user %d failed (%s): queued for retry",
            user.id,
            type(e).__name__,
        )
        enqueue(session, PROVISION, body.username, user.id)
    await session.commit()

    result = await session.execute(_user_q().where(User.id == user.id))
    return result.scalars().first()


@router.get("/me", response_model=UserOut, summary="Get the authenticated user")
async def get_me(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(_user_q().where(User.id == current_user.id))
    return result.scalars().first()


@router.put("/me", response_model=UserOut, summary="Update the authenticated user")
async def update_me(
    body: UserUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if body.username and body.username != current_user.username:
        # A username is also the Nextcloud login, which Nextcloud can't rename:
        # changing one would cut the user off from their files.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Usernames can't be changed",
        )

    if body.mail and str(body.mail) != current_user.mail:
        clash = await session.execute(select(User).where(User.mail == str(body.mail)))
        if clash.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Email already taken"
            )

    before = (current_user.firstname, current_user.name, current_user.mail)
    for field, value in body.model_dump(exclude_none=True, exclude={"username"}).items():
        if field == "password":
            setattr(current_user, "password", hash_password(value))
        elif field == "mail":
            setattr(current_user, "mail", str(value))
        else:
            setattr(current_user, field, value)

    if (current_user.firstname, current_user.name, current_user.mail) != before:
        # Rectification (GDPR art. 16) reaches Nextcloud too, retried until it does.
        enqueue(session, UPDATE, nc_login_of(current_user), current_user.id)
    await session.commit()
    result = await session.execute(_user_q().where(User.id == current_user.id))
    return result.scalars().first()


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the authenticated user",
)
async def delete_me(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        _deletable_user_q().where(User.id == current_user.id)
    )
    user = result.scalars().first()
    if user:
        await erase_user(session, user)


@router.get(
    "/",
    response_model=Page[UserOut],
    summary="List all users",
    dependencies=[Depends(require_admin)],
)
async def get_all_users(
    q: str | None = Query(
        default=None,
        description="Case-insensitive search across username, name, firstname and mail",
    ),
    role: str | None = Query(default=None, description="Only users holding this role"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = _user_q()
    if q:
        term = f"%{q}%"
        stmt = stmt.where(
            or_(
                User.username.ilike(term),
                User.name.ilike(term),
                User.firstname.ilike(term),
                User.mail.ilike(term),
            )
        )
    if role:
        # any() keeps this a single statement instead of loading every user's
        # roles and filtering in Python.
        stmt = stmt.where(User.roles.any(Role.name == role))
    return await paginate(session, stmt.order_by(User.id), limit, offset)


@router.get(
    "/{user_id}",
    response_model=UserOut,
    summary="Get a user by ID",
    dependencies=[Depends(require_admin)],
)
async def get_user(
    user_id: int,
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(_user_q().where(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return user


@router.delete(
    "/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a user by ID"
)
async def delete_user(
    user_id: int,
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(_deletable_user_q().where(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    await erase_user(session, user)


# ---------------------------------------------------------------------------
# Notifications  (scoped to the authenticated user)
# ---------------------------------------------------------------------------


@router.get(
    "/notification/",
    response_model=Page[NotificationOut],
    summary="Get all notifications",
)
async def get_notifications(
    unread_only: bool = Query(default=False, description="Only unread notifications"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Newest first — a notification list is read from the top.

    An unread *count* needs no dedicated endpoint: request
    `?unread_only=true&limit=1` and read `total`.
    """
    stmt = select(Notification).where(Notification.user_id == current_user.id)
    if unread_only:
        stmt = stmt.where(Notification.read.is_(False))
    return await paginate(
        session, stmt.order_by(Notification.date.desc()), limit, offset
    )


@router.post(
    "/notification/",
    response_model=NotificationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Send a notification to a user (admin/staff)",
)
async def create_notification(
    body: NotificationCreate,
    current_user: User = Depends(require_roles(ROLE_ADMIN, ROLE_STAFF)),
    session: AsyncSession = Depends(get_session),
):
    """Unlike the event hooks, this is the caller's whole intent — so a failure
    here is a real error and must surface rather than be swallowed."""
    target = await session.get(User, body.user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    notification = Notification(
        user_id=target.id, message=body.message, from_id=current_user.id
    )
    session.add(notification)
    await session.commit()
    await session.refresh(notification)
    # The same live hint core/notifications.py sends for the notifications it writes.
    await publish(user_channel(target.id), "notification", {"id": notification.id})
    return notification


@router.post(
    "/notification/broadcast",
    response_model=NotificationSent,
    status_code=status.HTTP_201_CREATED,
    summary="Send a notification to everyone, or to one role (admin)",
)
async def broadcast_notification(
    body: NotificationBroadcast,
    current_user: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    sent = await notify_role(session, body.role, body.message, from_id=current_user.id)
    return NotificationSent(sent=sent)


@router.put(
    "/notification/read-all",
    response_model=NotificationSent,
    summary="Mark every notification as read",
)
async def read_all_notifications(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Reports how many were *changed*, so calling it twice returns 0 the
    second time rather than the total."""
    result = await session.execute(
        select(Notification).where(
            Notification.user_id == current_user.id,
            Notification.read.is_(False),
        )
    )
    unread = result.scalars().all()
    for notification in unread:
        notification.read = True
    await session.commit()
    return NotificationSent(sent=len(unread))


@router.put(
    "/notification/read/{notification_id}",
    response_model=NotificationOut,
    summary="Mark a notification as read",
)
async def read_notification(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notif = result.scalars().first()
    if not notif:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found"
        )
    notif.read = True
    await session.commit()
    await session.refresh(notif)
    return notif


@router.put(
    "/notification/unread/{notification_id}",
    response_model=NotificationOut,
    summary="Mark a notification as unread",
)
async def unread_notification(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notif = result.scalars().first()
    if not notif:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found"
        )
    notif.read = False
    await session.commit()
    await session.refresh(notif)
    return notif


@router.get(
    "/notification/{notification_id}",
    response_model=NotificationOut,
    summary="Get a specific notification",
)
async def get_notification(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notif = result.scalars().first()
    if not notif:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found"
        )
    return notif


@router.delete(
    "/notification/{notification_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a notification",
)
async def delete_notification(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notif = result.scalars().first()
    if not notif:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found"
        )
    await session.delete(notif)
    await session.commit()


# ---------------------------------------------------------------------------
# Reminders  (scoped to the authenticated user)
# ---------------------------------------------------------------------------


@router.post(
    "/reminder/",
    response_model=ReminderOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a reminder",
)
async def create_reminder(
    body: ReminderCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    reminder = Reminder(
        user_id=current_user.id,
        date=body.date,
        title=body.title,
        description=body.description,
    )
    session.add(reminder)
    await session.commit()
    await session.refresh(reminder)
    return reminder


@router.get("/reminder/", response_model=Page[ReminderOut], summary="Get all reminders")
async def get_reminders(
    upcoming: bool = Query(default=False, description="Only reminders still in future"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Reminder).where(Reminder.user_id == current_user.id)
    if upcoming:
        stmt = stmt.where(Reminder.date >= datetime.now(timezone.utc))
    return await paginate(session, stmt.order_by(Reminder.date), limit, offset)


@router.delete(
    "/reminder/", status_code=status.HTTP_204_NO_CONTENT, summary="Delete all reminders"
)
async def delete_all_reminders(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Reminder).where(Reminder.user_id == current_user.id)
    )
    for reminder in result.scalars().all():
        await session.delete(reminder)
    await session.commit()


@router.get(
    "/reminder/{reminder_id}",
    response_model=ReminderOut,
    summary="Get a specific reminder",
)
async def get_reminder(
    reminder_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Reminder).where(
            Reminder.id == reminder_id,
            Reminder.user_id == current_user.id,
        )
    )
    reminder = result.scalars().first()
    if not reminder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found"
        )
    return reminder


@router.delete(
    "/reminder/{reminder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a specific reminder",
)
async def delete_reminder(
    reminder_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Reminder).where(
            Reminder.id == reminder_id,
            Reminder.user_id == current_user.id,
        )
    )
    reminder = result.scalars().first()
    if not reminder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found"
        )
    await session.delete(reminder)
    await session.commit()


@export_section("reminders")
async def _export_reminders(session: AsyncSession, user) -> list[dict]:
    rows = (
        await session.execute(
            select(Reminder)
            .where(Reminder.user_id == user.id)
            .order_by(Reminder.date, Reminder.id)
        )
    ).scalars()
    return [
        {"date": r.date.isoformat(), "title": r.title, "description": r.description}
        for r in rows
    ]
