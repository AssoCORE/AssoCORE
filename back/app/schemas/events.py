"""Event schemas for E1. `EventCreate` and `EventUpdate` are still in `classes.py`."""

from datetime import datetime

from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard


class EventOut(BaseSchema):
    """What every member sees of an event: counts, never who registered or attended."""

    id: int
    title: str
    description: str | None
    start_date: datetime
    end_date: datetime
    registrations_limits: int
    creator_id: int | None
    registered_count: int
    attended_count: int
    spots_left: int
    is_full: bool
    # A paid event's ticket price; None when it is free.
    price_cents: int | None = None
    # The caller's own status.
    is_registered: bool
    is_attending: bool
    is_event_staff: bool
    # The event's contacts, visible to members.
    staff: list[MemberCard]


class RegistrantOut(MemberCard):
    checked_in: bool
