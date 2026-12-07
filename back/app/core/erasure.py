"""Deleting an account (GDPR art. 17): `DELETE /user/me` and `DELETE /user/{id}`.

Each feature that stores personal data registers what erasure means for it,
next to its own code, like the export's sections:

    @erasure_step("role_history")
    async def _erase(session: AsyncSession, user: User) -> None:
        ...

A step runs inside the deleting transaction, before the user row goes: delete
the user's own rows, or detach what must outlive the account (a foreign key set
to NULL), and never delete other people's data. Steps must not commit:
`erase_user()` commits once, so the account and every step land together.
Relationships with a delete cascade on `User` (notifications, reminders,
`nc_account`, …) need no step.

Steps are explicit rather than left to ON DELETE clauses: SQLite, the test
database, doesn't enforce foreign keys.
"""

import logging
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

ErasureStep = Callable[[AsyncSession, Any], Awaitable[None]]
_steps: dict[str, ErasureStep] = {}

log = logging.getLogger(__name__)


def erasure_step(name: str):
    def decorate(fn: ErasureStep) -> ErasureStep:
        if name in _steps:
            raise ValueError(f"Erasure step {name!r} is already registered")
        _steps[name] = fn
        return fn

    return decorate


async def erase_user(session: AsyncSession, user) -> None:
    """Run every erasure step, delete the user, and commit.

    `user` must be loaded with every relationship a cascading delete touches
    (`_deletable_user_q()` in routes/user.py).
    """
    user_id = user.id
    for step in _steps.values():
        await step(session, user)
    await session.delete(user)
    await session.commit()
    log.info("Erased user %d", user_id)
