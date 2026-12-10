import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from nc_py_api import Nextcloud
from nc_py_api._exceptions import NextcloudException
from nc_py_api.files import FsNode

from app.core import nc_http
from app.core.crypto import decrypt_secret
from app.core.dependencies import get_current_user
from app.core.nextcloud import (
    dav_cookies,
    derive_nc_password,
    get_user_nc,
    nc_exception_to_http,
    nc_url,
    to_public_url,
)
from app.core.rate_limit import limiter
from app.db.models import User
from app.schemas.classes import (
    CopyRequest,
    FileNode,
    FolderCreate,
    MoveRequest,
    OfficeEmbed,
    OfficeNewRequest,
    OfficeOpenRequest,
    OfficeTab,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/storage", tags=["storage"])

# Native preview (#249): only these are ever sent inline. SVG and HTML can carry
# scripts, so they stay downloads, like every other type.
VIEWER_MAX_BYTES = int(os.getenv("VIEWER_MAX_BYTES", str(25 * 1024 * 1024)))
_INLINE_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "text/plain",
    # Sent as text/plain: the frontend renders it without raw HTML.
    "text/markdown",
}
# On every preview response, errors included: the browser never guesses a type,
# and a document opened directly runs no script and reaches no origin.
_VIEWER_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox",
}
_THUMBNAIL_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
# What Nextcloud Office opens: documents, spreadsheets, presentations.
OFFICE_EXTENSIONS = {"docx", "doc", "odt", "xlsx", "xls", "ods", "csv", "pptx", "odp"}
_BYTE_RANGE = re.compile(r"bytes=(\d+-\d*|-\d+)")
# Office's direct-editing links die after 10 minutes unused (DirectMapper::TOKEN_TTL).
_DIRECT_LINK_TTL = timedelta(minutes=10)
# A zip with no entry: what "download my space" returns for an empty space. Asking
# Nextcloud for a zip of no names would zip the whole root, shared folders included.
_EMPTY_ZIP = b"PK\x05\x06" + b"\x00" * 18


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _credentials(user: User) -> tuple[str, str]:
    """The Nextcloud login and password that act as `user`.

    Prefers the app password from a linked account; a decrypt failure (rotated key) degrades
    to the derived password rather than failing the request.
    """
    account = user.nc_account
    # The Nextcloud login lives on the account row (every account has one since
    # #198); the username is only a fallback for rows not reconciled yet.
    login = account.nc_username if account is not None else user.username
    if account is not None and account.app_password_enc:
        app_password = decrypt_secret(account.app_password_enc)
        if app_password:
            return login, app_password
    return login, derive_nc_password(login)


def _nc(user: User) -> Nextcloud:
    """Nextcloud client acting as `user`."""
    return get_user_nc(*_credentials(user))


async def _open(user: User, url: str, **kwargs) -> nc_http.Upstream:
    """Open a Nextcloud response as `user`, to relay it without buffering it."""
    credentials = _credentials(user)
    cookies = dav_cookies(get_user_nc(*credentials))
    if cookies is not None:
        kwargs.setdefault("cookies", cookies)
    return await asyncio.to_thread(nc_http.open_stream, credentials, url, **kwargs)


async def _file(nc: Nextcloud, path: str) -> FsNode:
    """The file at `path`: 404 when missing or a folder."""
    node: FsNode | None = await _run(nc.files.by_path, nc_http.safe_path(path))
    if node is None or node.is_dir:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File not found"
        )
    return node


def _node_to_schema(node: FsNode) -> FileNode:
    last_mod = node.info.last_modified
    if not isinstance(last_mod, datetime):
        last_mod = datetime(1970, 1, 1)
    return FileNode(
        name=node.name,
        path=node.user_path,
        is_dir=node.is_dir,
        size=node.info.size,
        mime_type=node.info.mimetype,
        last_modified=last_mod,
        etag=node.etag,
        file_id=node.file_id,
        # Team folders are mounted; shares from others are flagged shared.
        shared=node.is_mounted or node.is_shared,
        # W: write a file; C: create in a folder.
        can_write=any(p in (node.info.permissions or "") for p in "WC"),
    )


async def _run(func, *args, **kwargs):
    """Run a synchronous nc-py-api call in a thread pool."""
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except NextcloudException as e:
        raise nc_exception_to_http(e)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)
        )


# ---------------------------------------------------------------------------
# List / stat
# ---------------------------------------------------------------------------


@router.get(
    "/",
    response_model=list[FileNode],
    summary="List files and folders at the given path (default: root)",
)
async def list_files(
    path: str = Query(default="", description="Directory path relative to user root"),
    depth: int = Query(
        default=1, ge=1, le=5, description="How many directory levels to include"
    ),
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    nodes: list[FsNode] = await _run(nc.files.listdir, path, depth)
    return [_node_to_schema(n) for n in nodes]


@router.get(
    "/info",
    response_model=FileNode,
    summary="Get metadata for a specific file or folder",
)
async def get_info(
    path: str = Query(..., description="Path relative to user root"),
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    node: FsNode | None = await _run(nc.files.by_path, path)
    if node is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File or folder not found"
        )
    return _node_to_schema(node)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


@router.get(
    "/search",
    response_model=list[FileNode],
    summary="Search for files by name (supports * wildcard)",
)
async def search_files(
    q: str = Query(
        ..., min_length=1, description="Search term — use * as wildcard, e.g. '*.pdf'"
    ),
    path: str = Query(default="", description="Directory to search in (default: root)"),
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    pattern = q if "%" in q else f"%{q}%"
    nodes: list[FsNode] = await _run(nc.files.find, ["like", "name", pattern], path)
    return [_node_to_schema(n) for n in nodes]


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


@router.post(
    "/upload",
    response_model=FileNode,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a file",
)
async def upload_file(
    path: str = Query(
        ...,
        description="Destination path including filename, e.g. 'Documents/report.pdf'",
    ),
    file: UploadFile = File(...),
    overwrite: bool = Query(
        default=True, description="Overwrite if the file already exists"
    ),
    current_user: User = Depends(get_current_user),
):
    if not overwrite:
        nc = _nc(current_user)
        existing = await _run(nc.files.by_path, path)
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="File already exists"
            )

    content = await file.read()
    nc = _nc(current_user)
    node: FsNode = await _run(nc.files.upload, path, content)
    return _node_to_schema(node)


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------


@router.get(
    "/download",
    summary="Download a file, streamed from Nextcloud",
)
async def download_file(
    path: str = Query(..., description="File path relative to user root"),
    range_: str | None = Header(
        None, alias="Range", description="One byte range, to seek in a video"
    ),
    current_user: User = Depends(get_current_user),
):
    login, _ = _credentials(current_user)
    # One range only, passed to Nextcloud as is; anything else gets the whole file.
    ranged = range_ if range_ and _BYTE_RANGE.fullmatch(range_) else None
    upstream = await _open(
        current_user,
        nc_http.dav_url(login, path),
        headers={"Range": ranged} if ranged else None,
    )
    filename = nc_http.safe_path(path).rsplit("/", 1)[-1]
    return nc_http.relay(
        upstream,
        "application/octet-stream",
        {
            "Content-Disposition": nc_http.content_disposition("attachment", filename),
            "X-Content-Type-Options": "nosniff",
            "Accept-Ranges": "bytes",
        },
    )


@router.get(
    "/archive",
    summary="Download my space: the personal files, as a streamed zip",
)
@limiter.limit("6/minute")
async def download_space(
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Everything at the root of the user's own space. Shared folders and files others
    shared are left out: they belong to the association or to those others."""
    nc = _nc(current_user)
    nodes: list[FsNode] = await _run(nc.files.listdir, "", 1)
    names = [n.name for n in nodes if not n.is_mounted and not n.is_shared]
    headers = {
        "Content-Disposition": nc_http.content_disposition(
            "attachment", "mon-espace.zip"
        ),
        "X-Content-Type-Options": "nosniff",
    }
    if not names:
        return Response(_EMPTY_ZIP, media_type="application/zip", headers=headers)
    login, _ = _credentials(current_user)
    upstream = await _open(
        current_user,
        nc_http.dav_url(login, ""),
        params={"files": json.dumps(names)},
        headers={"Accept": "application/zip"},
    )
    return nc_http.relay(upstream, "application/zip", headers)


# ---------------------------------------------------------------------------
# Preview and thumbnails
# ---------------------------------------------------------------------------


@router.get(
    "/preview",
    summary="A PDF, image or text file, inline, for the viewer",
    responses={413: {"description": "Above VIEWER_MAX_BYTES"}, 415: {}},
)
async def preview_file(
    path: str = Query(..., description="File path relative to user root"),
    current_user: User = Depends(get_current_user),
):
    try:
        nc = _nc(current_user)
        node = await _file(nc, path)
        mime = (node.info.mimetype or "").split(";")[0].strip().lower()
        if mime not in _INLINE_TYPES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="This file can't be previewed: download it",
            )
        if node.info.size > VIEWER_MAX_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Too large to preview: download it",
            )
        login, _ = _credentials(current_user)
        upstream = await _open(current_user, nc_http.dav_url(login, path))
    except HTTPException as e:
        raise HTTPException(
            e.status_code, e.detail, headers={**(e.headers or {}), **_VIEWER_HEADERS}
        ) from None
    media_type = "text/plain; charset=utf-8" if mime.startswith("text/") else mime
    return nc_http.relay(
        upstream,
        media_type,
        {
            **_VIEWER_HEADERS,
            "Content-Disposition": nc_http.content_disposition("inline", node.name),
        },
    )


@router.get(
    "/thumbnail",
    summary="A file's thumbnail, from Nextcloud's previews",
    responses={404: {"description": "No such file, or no preview for its type"}},
)
async def thumbnail(
    path: str = Query(..., description="File path relative to user root"),
    size: int = Query(default=64, ge=16, le=512, description="Box side, in pixels"),
    current_user: User = Depends(get_current_user),
):
    """Fits in a `size` square, keeping the aspect ratio. Cached an hour by the browser:
    any other query parameter (the file's etag, say) is ignored, so adding one makes a
    new URL once the file changes."""
    upstream = await _open(
        current_user,
        f"{nc_url().rstrip('/')}/index.php/core/preview.png",
        params={"file": "/" + nc_http.safe_path(path), "x": size, "y": size, "a": "1"},
    )
    media_type = upstream.response.headers.get("Content-Type", "").split(";")[0]
    if media_type not in _THUMBNAIL_TYPES:
        upstream.close()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Not an image"
        )
    return nc_http.relay(
        upstream,
        media_type,
        {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"},
    )


# ---------------------------------------------------------------------------
# Nextcloud Office
# ---------------------------------------------------------------------------


def _instance_id(dav_file_id: str) -> str | None:
    """Nextcloud's instance id, the tail of a DAV file id (`00000421oc…`)."""
    match = re.fullmatch(r"\d+(oc[a-z0-9]+)", dav_file_id or "")
    return match.group(1) if match else None


@router.post(
    "/office/open",
    response_model=OfficeEmbed | OfficeTab,
    summary="Open a document, spreadsheet or presentation in Nextcloud Office",
    responses={415: {"description": "Not a type Office opens"}},
)
async def office_open(
    body: OfficeOpenRequest,
    current_user: User = Depends(get_current_user),
):
    """Embedded in AssoCORE when Office gives a token (`mode: embed`), else a link for a
    new tab (`mode: tab`). Either way Nextcloud decides: a read-only file opens
    read-only, and a file the user can't reach answers 404."""
    name = nc_http.safe_path(body.path).rsplit("/", 1)[-1]
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in OFFICE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Nextcloud Office doesn't open this type",
        )
    credentials = _credentials(current_user)
    nc = get_user_nc(*credentials)
    node = await _file(nc, body.path)
    file_id = node.info.fileid
    instance = _instance_id(node.file_id)

    token = None
    if instance:
        token = await asyncio.to_thread(nc_http.office_token, credentials, file_id)
    if token:
        capabilities = await _run(lambda: nc.capabilities)
        config = capabilities.get("richdocuments", {}).get("config", {})
        # Where Collabora calls Nextcloud back; richdocuments itself falls back to
        # Nextcloud's own address when the setting is empty.
        callback = (config.get("wopi_callback_url") or nc_url()).rstrip("/")
        return OfficeEmbed(
            url_src=token["urlSrc"],
            wopi_src=f"{callback}/index.php/apps/richdocuments/wopi/files/"
            f"{file_id}_{instance}",
            access_token=token["token"],
            access_token_ttl=token["token_ttl"] * 1000,
        )

    data = await _run(
        nc.ocs,
        "POST",
        "/ocs/v2.php/apps/richdocuments/api/v1/document",
        json={"fileId": file_id},
    )
    log.info("User %d opened a document through the direct link", current_user.id)
    return OfficeTab(
        url=to_public_url(data["url"]),
        expires_at=datetime.now(timezone.utc) + _DIRECT_LINK_TTL,
    )


# Which of Nextcloud's "new file" creators makes each kind, by the types it makes:
# Office's settings pick OOXML (.docx) or OpenDocument (.odt).
_OFFICE_KINDS = {
    "document": ("wordprocessingml.document", "opendocument.text"),
    "spreadsheet": ("spreadsheetml.sheet", "opendocument.spreadsheet"),
    "presentation": ("presentationml.presentation", "opendocument.presentation"),
}


@router.post(
    "/office/new",
    response_model=FileNode,
    status_code=status.HTTP_201_CREATED,
    summary="Create an empty document, spreadsheet or presentation, to open in Office",
    responses={409: {"description": "A file of that name is already there"}},
)
async def office_new(
    body: OfficeNewRequest,
    current_user: User = Depends(get_current_user),
):
    """From Nextcloud's empty template, as its own "New" menu does: a 0-byte file
    is not a valid document for other programs."""
    name = body.name.strip()
    if not name or "/" in name or name in (".", ".."):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Bad name")
    nc = _nc(current_user)
    creators = await _run(nc.ocs, "GET", "/ocs/v2.php/apps/files/api/v1/templates")
    wanted = _OFFICE_KINDS[body.kind]
    creator = next(
        (
            c
            for c in creators or []
            if c.get("app") == "richdocuments"
            and any(m.endswith(wanted) for m in c.get("mimetypes") or [])
        ),
        None,
    )
    if creator is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Nextcloud Office is not available",
        )
    extension = creator["extension"]
    if name.lower().endswith(extension.lower()):
        name = name[: -len(extension)]
    path = "/".join(p for p in (nc_http.safe_path(body.dir), name + extension) if p)
    try:
        existing = await _run(nc.files.by_path, path)
    except HTTPException as e:
        if e.status_code != status.HTTP_404_NOT_FOUND:
            raise
        existing = None
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="A file of that name is already there"
        )
    await _run(
        nc.ocs,
        "POST",
        "/ocs/v2.php/apps/files/api/v1/templates/create",
        json={"filePath": f"/{path}", "templatePath": "", "templateType": "user"},
    )
    node = await _file(nc, path)
    log.info("User %d created an office file", current_user.id)
    return _node_to_schema(node)


# ---------------------------------------------------------------------------
# Create folder
# ---------------------------------------------------------------------------


@router.post(
    "/folder",
    response_model=FileNode,
    status_code=status.HTTP_201_CREATED,
    summary="Create a folder (and all intermediate directories)",
)
async def create_folder(
    body: FolderCreate,
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    node: FsNode = await _run(nc.files.makedirs, body.path, True)
    if node is None:
        existing = await _run(nc.files.by_path, body.path)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to create folder",
            )
        return _node_to_schema(existing)
    return _node_to_schema(node)


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------


@router.delete(
    "/",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a file or folder (moves to trash if Nextcloud trash is enabled)",
)
async def delete(
    path: str = Query(..., description="Path relative to user root"),
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    await _run(nc.files.delete, path)


# ---------------------------------------------------------------------------
# Move / rename
# ---------------------------------------------------------------------------


@router.post(
    "/move",
    response_model=FileNode,
    summary="Move or rename a file or folder",
)
async def move(
    body: MoveRequest,
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    node: FsNode = await _run(nc.files.move, body.src, body.dst, body.overwrite)
    return _node_to_schema(node)


# ---------------------------------------------------------------------------
# Copy
# ---------------------------------------------------------------------------


@router.post(
    "/copy",
    response_model=FileNode,
    summary="Copy a file or folder",
)
async def copy(
    body: CopyRequest,
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    node: FsNode = await _run(nc.files.copy, body.src, body.dst, body.overwrite)
    return _node_to_schema(node)


# ---------------------------------------------------------------------------
# Favourites
# ---------------------------------------------------------------------------


@router.post(
    "/favourite",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Mark a file or folder as favourite",
)
async def set_favourite(
    path: str = Query(...),
    value: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    await _run(nc.files.setfav, path, value)


@router.get(
    "/favourites",
    response_model=list[FileNode],
    summary="List all files and folders marked as favourite",
)
async def list_favourites(
    current_user: User = Depends(get_current_user),
):
    nc = _nc(current_user)
    nodes: list[FsNode] = await _run(nc.files.list_by_criteria, ["favorite"])
    return [_node_to_schema(n) for n in nodes]
