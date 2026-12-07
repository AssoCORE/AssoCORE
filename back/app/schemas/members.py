"""How members see each other: a name and a username, never an email or phone (minimisation)."""

from app.schemas.classes import BaseSchema


class MemberCard(BaseSchema):
    id: int
    firstname: str
    name: str
    username: str
