"""Raw HTTP to Nextcloud, for what nc-py-api doesn't stream or wrap.

nc-py-api reads a whole download into memory (or a local file) before returning it.
These helpers open the upstream response instead and relay it chunk by chunk, so a
large file or a zip of a whole space passes through the backend in constant memory.
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import quote

import niquests
from fastapi import HTTPException, status
from fastapi.responses import StreamingResponse
from nc_py_api._exceptions import NextcloudException

from app.core.nextcloud import nc_exception_to_http, nc_url

log = logging.getLogger(__name__)

CHUNK = 64 * 1024
# Connect, then read between two chunks: a slow zip still streams.
TIMEOUT = (5, 120)


@dataclass
class Upstream:
    session: niquests.Session
    response: niquests.Response

    def close(self) -> None:
        self.response.close()
        self.session.close()

    def chunks(self) -> Iterator[bytes]:
        try:
            yield from self.response.iter_content(CHUNK)
        finally:
            self.close()


def safe_path(path: str) -> str:
    """The user-relative path, refused if it climbs out with `.` or `..`.

    Each segment is percent-encoded when the URL is built, but a client could still
    normalise `..` away and reach another of the user's DAV collections.
    """
    parts = [p for p in path.strip("/").split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bad path")
    return "/".join(parts)


def dav_url(login: str, path: str) -> str:
    segments = [quote(login, safe="")]
    segments += [quote(p, safe="") for p in safe_path(path).split("/") if p]
    return f"{nc_url().rstrip('/')}/remote.php/dav/files/" + "/".join(segments)


def open_stream(
    auth: tuple[str, str],
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    cookies=None,
) -> Upstream:
    """GET `url` as the user, without reading the body. Blocking: call it in a thread.

    Anything but a 200, or a 206 for a range, closes the response and raises the
    matching HTTPException.
    """
    session = niquests.Session()
    try:
        response = session.get(
            url,
            params=params,
            headers=headers,
            cookies=cookies,
            auth=auth,
            stream=True,
            timeout=TIMEOUT,
        )
    except niquests.RequestException as e:
        session.close()
        log.warning("Nextcloud unreachable for a stream: %s", type(e).__name__)
        raise nc_exception_to_http(e) from None
    if response.status_code not in (200, 206):
        code = response.status_code
        response.close()
        session.close()
        raise nc_exception_to_http(NextcloudException(code, "upstream"))
    return Upstream(session, response)


def relay(
    upstream: Upstream, media_type: str, headers: dict[str, str]
) -> StreamingResponse:
    """Hand an opened upstream to the client, keeping its length when it has one,
    and the part it is when a range was asked."""
    length = upstream.response.headers.get("Content-Length")
    if length and length.isdigit():
        headers = {**headers, "Content-Length": length}
    status_code = upstream.response.status_code
    if status_code == 206:
        headers = {**headers, "Content-Range": upstream.response.headers.get("Content-Range", "")}
    return StreamingResponse(
        upstream.chunks(),
        status_code=206 if status_code == 206 else 200,
        media_type=media_type,
        headers=headers,
    )


def content_disposition(kind: str, filename: str) -> str:
    """RFC 6266: an ASCII fallback in `filename`, the real name in `filename*`.

    The fallback drops quotes, backslashes and control characters, which would end or
    split the header; `filename*` percent-encodes everything, so any name survives.
    """
    ascii_name = "".join(
        c if 0x20 <= ord(c) < 0x7F and c not in '"\\' else "_" for c in filename
    )
    return (
        f'{kind}; filename="{ascii_name or "file"}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )


def office_token(auth: tuple[str, str], file_id: int) -> dict | None:
    """Nextcloud Office's editor token for a file, as its own web viewer asks for it.

    `{urlSrc, token, token_ttl}`: the editor's address, the WOPI token and its expiry
    (epoch seconds). This route is internal to Office (spike #248), so anything but a
    refusal returns None and the caller falls back to the documented direct link.
    Blocking: call it in a thread.
    """
    url = f"{nc_url().rstrip('/')}/index.php/apps/richdocuments/token"
    try:
        with niquests.Session() as session:
            response = session.post(
                url,
                json={"fileId": file_id},
                headers={"OCS-APIRequest": "true"},
                auth=auth,
                timeout=(5, 30),
            )
    except niquests.RequestException as e:
        log.warning("Nextcloud unreachable for an Office token: %s", type(e).__name__)
        raise nc_exception_to_http(e) from None
    if response.status_code in (401, 403):
        raise nc_exception_to_http(NextcloudException(403, "office"))
    try:
        data = response.json() if response.status_code == 200 else None
    except ValueError:
        data = None
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("token"), str)
        or not isinstance(data.get("token_ttl"), int)
        or not str(data.get("urlSrc", "")).startswith(("http://", "https://"))
    ):
        log.warning(
            "Office token route answered %d: falling back to the direct link",
            response.status_code,
        )
        return None
    return data
