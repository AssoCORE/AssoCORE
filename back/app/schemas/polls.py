"""Poll schemas (F8)."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

Mode = Literal["public", "hidden", "anonymous"]
ResultsVisibility = Literal["always", "after_vote", "after_close"]


class PollOptionOut(BaseSchema):
    id: int
    label: str
    position: int
    # None while the caller may not see the results.
    count: int | None
    # Who chose it: `public` polls only, once the caller may see the results.
    voters: list[MemberCard] | None


class PollOut(BaseSchema):
    id: int
    question: str
    description: str | None
    mode: Mode
    max_choices: int
    # Voting again replaces the earlier choices; always false for `anonymous` polls.
    allow_vote_change: bool
    # `anonymous` polls are always "after_close".
    results_visibility: ResultsVisibility
    audience: Literal["all", "roles"]
    audience_roles: list[str]
    announce_in_feed: bool
    closes_at: datetime | None
    closed_at: datetime | None
    created_at: datetime
    # None once the creator's account is deleted.
    creator: MemberCard | None
    is_open: bool
    # The caller is in the audience and the poll is open (and, if votes are final, they haven't voted).
    can_vote: bool
    # The caller may edit, delete or close it.
    can_manage: bool
    has_voted: bool
    # The caller's choices; always empty for `anonymous` polls, whose choices are unknowable.
    my_votes: list[int]
    results_visible: bool
    # How many people voted: with the results, and for managers of an open anonymous poll.
    voters_count: int | None
    # A closed anonymous poll with fewer voters than the minimum: counts withheld.
    too_few_voters: bool
    options: list[PollOptionOut]


def _clean_roles(roles: list[str] | None) -> list[str] | None:
    return None if roles is None else sorted({r.strip() for r in roles if r.strip()})


def _clean_options(options: list[str]) -> list[str]:
    cleaned = [o.strip() for o in options]
    if any(not o for o in cleaned):
        raise ValueError("an option is empty")
    if len({o.casefold() for o in cleaned}) != len(cleaned):
        raise ValueError("options must be different")
    return cleaned


class PollCreate(BaseSchema):
    question: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(None, max_length=5000)
    mode: Mode = "public"
    max_choices: int = Field(1, ge=1, le=20)
    allow_vote_change: bool = True
    results_visibility: ResultsVisibility = "after_vote"
    audience: Literal["all", "roles"] = "all"
    audience_roles: list[str] = Field(default_factory=list, max_length=20)
    announce_in_feed: bool = False
    closes_at: datetime | None = None
    options: list[str] = Field(..., min_length=2, max_length=20)

    _roles = field_validator("audience_roles")(_clean_roles)
    _options = field_validator("options")(_clean_options)

    @field_validator("options")
    @classmethod
    def _label_length(cls, v: list[str]) -> list[str]:
        if any(len(o) > 255 for o in v):
            raise ValueError("an option is longer than 255 characters")
        return v

    @field_validator("closes_at")
    @classmethod
    def _naive_utc(cls, v: datetime | None) -> datetime | None:
        # The DateTime columns hold naive UTC.
        if v is not None and v.tzinfo is not None:
            v = v.astimezone(timezone.utc).replace(tzinfo=None)
        return v

    @model_validator(mode="after")
    def _consistent(self):
        if self.audience == "roles" and not self.audience_roles:
            raise ValueError("audience_roles is required when audience is 'roles'")
        if self.audience == "all":
            self.audience_roles = []
        if self.max_choices > len(self.options):
            raise ValueError("max_choices is more than the number of options")
        if self.mode == "anonymous":
            # Live counts would reveal each vote to whoever watches them change.
            self.results_visibility = "after_close"
            # Nothing links a voter to their options, so a vote can't be undone.
            self.allow_vote_change = False
        return self


class PollUpdate(PollCreate):
    """The whole poll again: allowed only before the first vote."""


class VoteIn(BaseSchema):
    option_ids: list[int] = Field(..., min_length=1, max_length=20)

    @field_validator("option_ids")
    @classmethod
    def _unique(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v):
            raise ValueError("option_ids has duplicates")
        return v
