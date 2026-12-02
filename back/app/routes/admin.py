"""Admin-only views of the API itself."""

from fastapi import APIRouter, Depends, Request

from app.core.dependencies import require_admin

router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)


@router.get(
    "/openapi.json",
    summary="The API's OpenAPI schema (admins only)",
    include_in_schema=False,
)
async def openapi_schema(request: Request) -> dict:
    # Served whatever the environment: in production it is the only way to get
    # the schema, since the public /openapi.json is off there.
    return request.app.openapi()
