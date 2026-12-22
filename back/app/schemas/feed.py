"""Activity feed schemas (F9)."""

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

# The fixed reaction set. Stored as the ASCII keys, so a reaction doesn't depend
# on whether the client sends ❤️ with or without its variation selector.
REACTIONS = {
    "👍": "thumbs_up",
    "👎": "thumbs_down",
    "❤️": "heart",
    "🎉": "party",
    "😂": "laugh",
    "😮": "wow",
    "😢": "sad",
}
REACTION_GLYPHS = {key: glyph for glyph, key in REACTIONS.items()}

MAX_IMAGES_PER_POST = 10
COMMENT_MAX_CHARS = 2000
BODY_MAX_CHARS = 20_000


class PostImageOut(BaseSchema):
    id: int
    position: int
    filename: str
    content_type: str
    size: int


class PostOut(BaseSchema):
    id: int
    kind: Literal["post", "event", "poll", "newsletter"]
    # None once the author's account is deleted ("Utilisateur supprimé").
    author: MemberCard | None
    title: str | None
    body_md: str | None
    audience: Literal["all", "roles"]
    # Role names when `audience` is "roles".
    audience_roles: list[str]
    pinned: bool
    comments_enabled: bool
    event_id: int | None
    poll_id: int | None
    newsletter_id: int | None
    images: list[PostImageOut]
    # Emoji → count, for the emoji that have any.
    reactions: dict[str, int]
    my_reactions: list[str]
    comment_count: int
    created_at: datetime
    updated_at: datetime
    # Set when the body was edited: the UI shows "modifié".
    edited_at: datetime | None


def _clean_roles(roles: list[str] | None) -> list[str] | None:
    return None if roles is None else sorted({r.strip() for r in roles if r.strip()})


class PostCreate(BaseSchema):
    title: str | None = Field(None, max_length=255)
    body_md: str = Field(..., min_length=1, max_length=BODY_MAX_CHARS)
    audience: Literal["all", "roles"] = "all"
    audience_roles: list[str] = Field(default_factory=list, max_length=20)
    comments_enabled: bool = True
    # Images uploaded beforehand through POST /feed/images, in display order.
    image_ids: list[int] = Field(default_factory=list, max_length=MAX_IMAGES_PER_POST)

    _roles = field_validator("audience_roles")(_clean_roles)

    @model_validator(mode="after")
    def _audience(self):
        if self.audience == "roles" and not self.audience_roles:
            raise ValueError("audience_roles is required when audience is 'roles'")
        if self.audience == "all":
            self.audience_roles = []
        if len(set(self.image_ids)) != len(self.image_ids):
            raise ValueError("image_ids has duplicates")
        return self


class PostUpdate(BaseSchema):
    """Every field optional; a field left out is unchanged."""

    title: str | None = Field(None, max_length=255)
    body_md: str | None = Field(None, min_length=1, max_length=BODY_MAX_CHARS)
    audience: Literal["all", "roles"] | None = None
    audience_roles: list[str] | None = Field(None, max_length=20)
    comments_enabled: bool | None = None
    # The post's images afterwards, in order: attached ones to keep, new uploads
    # to add. Left out, the images are unchanged.
    image_ids: list[int] | None = Field(None, max_length=MAX_IMAGES_PER_POST)

    _roles = field_validator("audience_roles")(_clean_roles)

    @model_validator(mode="after")
    def _ids(self):
        if self.image_ids is not None and len(set(self.image_ids)) != len(
            self.image_ids
        ):
            raise ValueError("image_ids has duplicates")
        return self


class CommentOut(BaseSchema):
    id: int
    post_id: int
    # None for a deleted comment, and once the author's account is deleted.
    author: MemberCard | None
    # None for a deleted comment ("commentaire supprimé"), except for moderators
    # until the content is purged.
    body: str | None
    deleted: bool
    created_at: datetime
    edited_at: datetime | None


class CommentIn(BaseSchema):
    body: str = Field(..., min_length=1, max_length=COMMENT_MAX_CHARS)

    @field_validator("body")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("body is empty")
        return v


class CommentRevisionOut(BaseSchema):
    body: str
    created_at: datetime
