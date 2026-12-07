"""Nextcloud work that must not be lost when Nextcloud is down.

Every AssoCORE account has a Nextcloud account. Changing or deleting it used to
be a best-effort call that silently gave up when Nextcloud was unreachable,
leaving a deleted member's Nextcloud account (email, name, files) behind (a
GDPR art. 17 failure) or Nextcloud with an outdated name or email (art. 16).

Now each change is a `nextcloud_jobs` row that the background worker retries
with backoff until it succeeds:

- `delete`: on erasure. The row keeps only the Nextcloud login, and is deleted
  as soon as the Nextcloud account is.
- `update`: name and email, after the user edits their profile.
- `provision`: an account Nextcloud never got (it was down at registration).
- `sync`: the member's role groups and personal quota (core/shared_folders.py).

A daily reconcile re-queues jobs that ran out of attempts and fills in what
should exist, so nothing is given up on for good.
"""

import logging
from datetime import timedelta

from nc_py_api._exceptions import NextcloudException
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure import erasure_step
from app.core.nextcloud import ensure_nc_account, get_async_admin_nc, owns_account
from app.core.worker import FAILED, PENDING, claim, fail, poller, utcnow

PROVISION, UPDATE, DELETE, SYNC = "provision", "update", "delete", "sync"
MAX_ATTEMPTS = 12  # with the worker's backoff: about 17 hours of retries
BATCH = 5

log = logging.getLogger(__name__)


def enqueue(session: AsyncSession, action: str, nc_username: str, user_id=None):
    """Queue a job in the caller's transaction (the caller commits)."""
    from app.db.models import NextcloudJob

    session.add(NextcloudJob(action=action, nc_username=nc_username, user_id=user_id))


def nc_login_of(user) -> str:
    """The Nextcloud login of `user`: its linked account's, else its username."""
    account = user.nc_account
    return account.nc_username if account is not None else user.username


# ---------------------------------------------------------------------------
# Running the jobs
# ---------------------------------------------------------------------------


async def _run(session: AsyncSession, job) -> None:
    """Perform one job. Raises to have it retried."""
    from app.core.shared_folders import sync_member
    from app.db.models import NextcloudAccount, User

    if job.action == DELETE:
        nc = get_async_admin_nc()
        owned = await owns_account(nc, job.nc_username)
        if owned is None:
            return  # already gone is what we wanted
        if not owned:
            # Not an account AssoCORE created (#374): never delete someone else's.
            log.warning(
                "Job %d: the Nextcloud account isn't AssoCORE's, not deleting it",
                job.id,
            )
            return
        try:
            await nc.users.delete(job.nc_username)
        except NextcloudException as e:
            if e.status_code != 404:
                raise
        return

    user = await session.get(User, job.user_id) if job.user_id else None
    if user is None:
        return  # the account was deleted since: nothing left to do

    account = (
        await session.execute(
            select(NextcloudAccount).where(NextcloudAccount.user_id == user.id)
        )
    ).scalar_one_or_none()

    if job.action == UPDATE:
        if account is not None and account.app_password_enc:
            # A linked account is the member's own: they manage its details there.
            return
        if not await owns_account(get_async_admin_nc(), job.nc_username):
            return  # gone, or not AssoCORE's to change (#374)
        await get_async_admin_nc().users.edit(
            job.nc_username,
            email=user.mail,
            displayname=f"{user.firstname} {user.name}",
        )
    elif job.action == PROVISION:
        ok = await ensure_nc_account(
            job.nc_username,
            email=user.mail,
            display_name=f"{user.firstname} {user.name}",
            user_id=user.id,
        )
        if not ok:
            raise RuntimeError("Nextcloud unreachable")
        if account is not None:
            account.checked_at = utcnow()
        await sync_member(session, user.id, job.nc_username)
    elif job.action == SYNC:
        await sync_member(session, user.id, job.nc_username)


@poller("nextcloud_jobs")
async def run_nextcloud_jobs(session: AsyncSession) -> int:
    from app.db.models import NextcloudJob

    # IDs, not objects: after a failed job the rollback expires every loaded
    # object, and an async session can't reload an expired attribute lazily.
    job_ids = [job.id for job in await claim(session, NextcloudJob, batch=BATCH)]
    for job_id in job_ids:
        job = await session.get(NextcloudJob, job_id)
        if job is None:
            continue
        try:
            await _run(session, job)
        except Exception as error:
            await session.rollback()
            job = await session.get(NextcloudJob, job_id)
            if job is not None:
                await fail(session, job, error, max_attempts=MAX_ATTEMPTS)
            continue
        # Done: the row (and the login it holds) has no reason to stay.
        await session.delete(job)
        await session.commit()
    return len(job_ids)


# ---------------------------------------------------------------------------
# Daily reconcile
# ---------------------------------------------------------------------------


@poller("reconcile_nextcloud", every=timedelta(days=1))
async def reconcile_nextcloud(session: AsyncSession) -> int:
    """Re-queue jobs that ran out of attempts, and give every user a Nextcloud
    account row plus a provision job when Nextcloud never confirmed it."""
    from app.db.models import NextcloudAccount, NextcloudJob, User

    requeued = (
        await session.execute(
            update(NextcloudJob)
            .where(NextcloudJob.status == FAILED)
            .values(status=PENDING, attempts=0, run_at=utcnow(), locked_until=None)
        )
    ).rowcount or 0

    # Accounts Nextcloud never confirmed, with no job already on them. Queried
    # before adding the missing rows below: autoflush would otherwise return
    # those new rows here too, and queue them twice.
    unconfirmed = (
        (
            await session.execute(
                select(NextcloudAccount).where(
                    NextcloudAccount.checked_at.is_(None),
                    NextcloudAccount.app_password_enc.is_(None),
                    ~NextcloudAccount.user_id.in_(
                        select(NextcloudJob.user_id).where(
                            NextcloudJob.action == PROVISION,
                            NextcloudJob.user_id.is_not(None),
                        )
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    # Users registered before rows were created at registration, or whose row
    # creation failed.
    missing = (
        (
            await session.execute(
                select(User).where(~User.id.in_(select(NextcloudAccount.user_id)))
            )
        )
        .scalars()
        .all()
    )

    for user in missing:
        session.add(NextcloudAccount(user_id=user.id, nc_username=user.username))

    queued = 0
    for account in unconfirmed:
        enqueue(session, PROVISION, account.nc_username, account.user_id)
        queued += 1
    for user in missing:
        enqueue(session, PROVISION, user.username, user.id)
        queued += 1

    # Groups and quotas, for drift and for members from before #250. Not counted
    # below: these jobs run at once, so counting them would re-queue them forever.
    from app.core.shared_folders import enqueue_sync_all

    await enqueue_sync_all(session)

    await session.commit()
    done = requeued + len(missing)
    if requeued or queued:
        log.info(
            "Nextcloud reconcile: %d job(s) re-queued, %d account row(s) added, "
            "%d provision job(s) queued",
            requeued,
            len(missing),
            queued,
        )
    # Report only what this run changed, so a quiet day lets the poller idle.
    return done


# ---------------------------------------------------------------------------
# Erasure
# ---------------------------------------------------------------------------


@erasure_step("nextcloud")
async def _erase_nextcloud(session: AsyncSession, user) -> None:
    """Drop the account's pending jobs and queue the deletion of its Nextcloud
    account. Queued in the same transaction, so it can't be lost."""
    from app.db.models import NextcloudJob

    await session.execute(delete(NextcloudJob).where(NextcloudJob.user_id == user.id))
    enqueue(session, DELETE, nc_login_of(user))
