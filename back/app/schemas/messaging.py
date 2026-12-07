"""Messaging schemas (F6)."""

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

Kind = Literal["direct", "group", "event", "role"]


class AttachmentOut(BaseSchema):
    id: int
    filename: str
    content_type: str
    size: int
    # Shown in place (png, jpeg, gif, webp); anything else downloads.
    inline: bool


class MessageOut(BaseSchema):
    id: int
    conversation_id: int
    # None once the sender's account is deleted ("Utilisateur supprimé").
    sender: MemberCard | None
    # None for a deleted message ("message supprimé"), unless an admin asked
    # for deleted content outside a DM, and once its content is purged.
    body: str | None
    deleted: bool
    created_at: datetime
    # Set when edited: "modifié", with the earlier versions at /message/{id}/revisions.
    edited_at: datetime | None
    # Download at GET /attachment/{id}. Empty for a deleted message.
    attachments: list[AttachmentOut] = []


class MessagePage(BaseSchema):
    """History, oldest first. A cursor page rather than `Page[T]`: offsets
    shift as messages arrive. Ask for older ones with `before_id` = the first item's ID.
    """

    items: list[MessageOut]
    has_more: bool


class ConversationOut(BaseSchema):
    id: int
    kind: Kind
    # The group's name, the event's title, the role's label; None for a DM.
    title: str | None
    # The other person, for a DM (None once their account is deleted).
    other_member: MemberCard | None
    event_id: int | None
    role: str | None
    my_role: Literal["owner", "member"]
    members_count: int
    archived: bool
    can_post: bool
    unread_count: int
    last_message: MessageOut | None
    last_activity: datetime


class ConversationMemberOut(BaseSchema):
    id: int
    firstname: str
    name: str
    username: str
    role: Literal["owner", "member"]
    joined_at: datetime


class DirectIn(BaseSchema):
    user_id: int


class GroupIn(BaseSchema):
    title: str = Field(..., min_length=1, max_length=255)
    member_ids: list[int] = Field(default_factory=list, max_length=256)


class RenameIn(BaseSchema):
    title: str = Field(..., min_length=1, max_length=255)


class MessageIn(BaseSchema):
    body: str = Field(..., min_length=1, max_length=4000)

    @field_validator("body")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("body is empty")
        return v


class MessageSend(BaseSchema):
    """Text, attachments uploaded beforehand (`POST /conversation/{id}/attachments`), or both."""

    body: str | None = Field(None, max_length=4000)
    attachment_ids: list[int] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _something(self):
        if self.body is not None and not self.body.strip():
            self.body = None
        if self.body is None and not self.attachment_ids:
            raise ValueError("a message needs a body or an attachment")
        if len(set(self.attachment_ids)) != len(self.attachment_ids):
            raise ValueError("attachment_ids repeats an ID")
        return self


class ReadIn(BaseSchema):
    message_id: int


class RevisionOut(BaseSchema):
    body: str
    created_at: datetime
