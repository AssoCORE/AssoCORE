"""Storage (#249): streamed downloads, the viewer's preview, thumbnails, the space's
zip and Nextcloud Office. Nextcloud is faked: `_nc` for metadata, `open_stream` and
`office_token` for the raw HTTP."""

import io
import json
import zipfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core import nc_http
from app.routes import storage
from tests.test_roles import _auth, _register_and_login


def _node(name, mime="", size=10, is_dir=False, mounted=False, shared=False):
    return SimpleNamespace(
        name=name,
        is_dir=is_dir,
        is_mounted=mounted,
        is_shared=shared,
        file_id="00000421ocabc123",
        info=SimpleNamespace(mimetype=mime, size=size, fileid=421),
    )


class FakeUpstream:
    def __init__(self, body=b"data", content_type="application/octet-stream"):
        self.body = body
        self.closed = False
        self.response = SimpleNamespace(
            status_code=200,
            headers={"Content-Length": str(len(body)), "Content-Type": content_type},
        )

    def chunks(self):
        yield self.body
        self.closed = True

    def close(self):
        self.closed = True


@pytest.fixture
def nc():
    client = MagicMock()
    with patch.object(storage, "_nc", return_value=client), patch.object(
        storage, "get_user_nc", return_value=client
    ):
        yield client


@pytest.fixture
def upstream():
    calls = []
    fake = FakeUpstream()

    def open_stream(auth, url, **kwargs):
        calls.append((url, kwargs))
        return fake

    with patch.object(nc_http, "open_stream", side_effect=open_stream):
        yield fake, calls


async def _login(client, name):
    _, tokens = await _register_and_login(client, name)
    return _auth(tokens)


# --- download ---


async def test_download_streams_with_an_rfc6266_filename(client, upstream):
    fake, calls = upstream
    headers = await _login(client, "st_dl")

    resp = await client.get(
        "/storage/download",
        params={"path": 'Docs/Rapport "final" é.txt'},
        headers=headers,
    )

    assert resp.status_code == 200, resp.text
    assert resp.content == b"data"
    assert resp.headers["content-disposition"] == (
        'attachment; filename="Rapport _final_ _.txt"; '
        "filename*=UTF-8''Rapport%20%22final%22%20%C3%A9.txt"
    )
    assert resp.headers["x-content-type-options"] == "nosniff"
    login, file = calls[0][0].split("/remote.php/dav/files/")[1].split("/", 1)
    assert login.startswith("st_dl")
    assert file == "Docs/Rapport%20%22final%22%20%C3%A9.txt"
    assert fake.closed


async def test_download_passes_one_range_for_seeking(client, upstream):
    fake, calls = upstream
    fake.response.status_code = 206
    fake.response.headers["Content-Range"] = "bytes 0-3/100"
    headers = await _login(client, "st_range")

    resp = await client.get(
        "/storage/download",
        params={"path": "intro.mp4"},
        headers={**headers, "Range": "bytes=0-3"},
    )
    assert resp.status_code == 206
    assert resp.headers["content-range"] == "bytes 0-3/100"
    assert resp.headers["accept-ranges"] == "bytes"
    assert calls[0][1]["headers"] == {"Range": "bytes=0-3"}

    # Several ranges, or anything odd, get the whole file.
    fake.response.status_code = 200
    await client.get(
        "/storage/download",
        params={"path": "intro.mp4"},
        headers={**headers, "Range": "bytes=0-1,5-9"},
    )
    assert calls[1][1]["headers"] is None


def test_a_member_keeps_their_nextcloud_client_until_idle(monkeypatch):
    from app.core import nextcloud

    monkeypatch.setattr(nextcloud, "_clients", type(nextcloud._clients)())
    first = nextcloud.get_user_nc("alice", "secret")
    assert nextcloud.get_user_nc("alice", "secret") is first
    assert nextcloud.get_user_nc("alice", "rotated") is not first
    assert nextcloud.get_user_nc("bob", "secret") is not first

    clock = [nextcloud.time.monotonic() + nextcloud._CLIENT_IDLE + 1]
    monkeypatch.setattr(nextcloud.time, "monotonic", lambda: clock[0])
    assert nextcloud.get_user_nc("alice", "secret") is not first


@pytest.mark.parametrize("path", ["../x", "a/../../b", "./a"])
async def test_paths_that_climb_out_are_refused(client, upstream, path):
    _, calls = upstream
    headers = await _login(client, f"st_dots{len(path)}")

    resp = await client.get("/storage/download", params={"path": path}, headers=headers)

    assert resp.status_code == 400
    assert calls == []


async def test_storage_needs_a_login(client):
    for route in ("download", "preview", "thumbnail"):
        resp = await client.get(f"/storage/{route}", params={"path": "a.png"})
        assert resp.status_code in (401, 403), route
    assert (await client.get("/storage/archive")).status_code in (401, 403)


# --- preview ---


@pytest.mark.parametrize(
    "mime,sent",
    [
        ("application/pdf", "application/pdf"),
        ("image/png", "image/png"),
        ("text/plain", "text/plain; charset=utf-8"),
        ("text/markdown", "text/plain; charset=utf-8"),
    ],
)
async def test_preview_sends_allowed_types_inline(client, nc, upstream, mime, sent):
    nc.files.by_path.return_value = _node("f", mime)
    headers = await _login(client, f"st_prev_{mime.replace('/', '_')}")

    resp = await client.get("/storage/preview", params={"path": "f"}, headers=headers)

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == sent
    assert resp.headers["content-disposition"].startswith("inline;")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-security-policy"] == "sandbox"


@pytest.mark.parametrize(
    "node,code",
    [
        (_node("x.svg", "image/svg+xml"), 415),
        (_node("x.html", "text/html"), 415),
        (_node("x.docx", "application/msword"), 415),
        (_node("big.pdf", "application/pdf", size=storage.VIEWER_MAX_BYTES + 1), 413),
        (_node("dir", "httpd/unix-directory", is_dir=True), 404),
    ],
)
async def test_preview_refuses_with_the_safe_headers(client, nc, upstream, node, code):
    _, calls = upstream
    nc.files.by_path.return_value = node
    headers = await _login(client, f"st_refuse_{node.name}")

    resp = await client.get(
        "/storage/preview", params={"path": node.name}, headers=headers
    )

    assert resp.status_code == code, resp.text
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-security-policy"] == "sandbox"
    assert calls == []


# --- thumbnails ---


async def test_thumbnail_forwards_nextcloud_previews(client, upstream):
    fake, calls = upstream
    fake.response.headers["Content-Type"] = "image/png"
    headers = await _login(client, "st_thumb")

    resp = await client.get(
        "/storage/thumbnail",
        params={"path": "Photos/a.jpg", "size": 128},
        headers=headers,
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["cache-control"] == "private, max-age=3600"
    url, kwargs = calls[0]
    assert url.endswith("/index.php/core/preview.png")
    assert kwargs["params"] == {"file": "/Photos/a.jpg", "x": 128, "y": 128, "a": "1"}


async def test_thumbnail_refuses_what_isnt_an_image(client, upstream):
    fake, _ = upstream
    fake.response.headers["Content-Type"] = "text/html"
    headers = await _login(client, "st_thumb_html")

    resp = await client.get(
        "/storage/thumbnail", params={"path": "a.png"}, headers=headers
    )

    assert resp.status_code == 502
    assert fake.closed


async def test_thumbnail_size_is_bounded(client):
    headers = await _login(client, "st_thumb_size")
    for size in (8, 1024):
        resp = await client.get(
            "/storage/thumbnail",
            params={"path": "a.png", "size": size},
            headers=headers,
        )
        assert resp.status_code == 422, size


# --- download my space ---


async def test_archive_zips_only_the_personal_space(client, nc, upstream):
    _, calls = upstream
    nc.files.listdir.return_value = [
        _node("Notes", is_dir=True),
        _node("cv.pdf"),
        _node("Bureau", is_dir=True, mounted=True),  # a Team folder
        _node("From Ada", is_dir=True, shared=True),  # shared by someone else
    ]
    headers = await _login(client, "st_zip")

    resp = await client.get("/storage/archive", headers=headers)

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    assert "mon-espace.zip" in resp.headers["content-disposition"]
    url, kwargs = calls[0]
    # The root of the user's own space.
    assert url.split("/remote.php/dav/files/")[1].startswith("st_zip")
    assert "/" not in url.split("/remote.php/dav/files/")[1]
    assert json.loads(kwargs["params"]["files"]) == ["Notes", "cv.pdf"]
    assert kwargs["headers"] == {"Accept": "application/zip"}


async def test_an_empty_space_is_an_empty_zip(client, nc, upstream):
    _, calls = upstream
    nc.files.listdir.return_value = [_node("Bureau", is_dir=True, mounted=True)]
    headers = await _login(client, "st_zip_empty")

    resp = await client.get("/storage/archive", headers=headers)

    assert resp.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(resp.content)).namelist() == []
    assert calls == []  # never "zip everything"


# --- Nextcloud Office ---


async def test_office_opens_embedded(client, nc):
    nc.files.by_path.return_value = _node("budget.ods")
    nc.capabilities = {
        "richdocuments": {"config": {"wopi_callback_url": "http://nextcloud/"}}
    }
    token = {
        "urlSrc": "https://office.test/cool.html?",
        "token": "t0k",
        "token_ttl": 2000,
    }
    headers = await _login(client, "st_office")

    with patch.object(nc_http, "office_token", return_value=token) as office_token:
        resp = await client.post(
            "/storage/office/open", json={"path": "Bureau/budget.ods"}, headers=headers
        )

    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "mode": "embed",
        "url_src": "https://office.test/cool.html?",
        "wopi_src": "http://nextcloud/index.php/apps/richdocuments/wopi/files/421_ocabc123",
        "access_token": "t0k",
        "access_token_ttl": 2_000_000,
    }
    assert office_token.call_args.args[1] == 421


async def test_office_falls_back_to_a_direct_link(client, nc, monkeypatch):
    monkeypatch.setenv("NEXTCLOUD_URL", "http://nextcloud")
    monkeypatch.setenv("NEXTCLOUD_PUBLIC_URL", "https://files.test")
    nc.files.by_path.return_value = _node("cr.docx")
    nc.ocs.return_value = {"url": "http://nextcloud/apps/richdocuments/direct/abc"}
    headers = await _login(client, "st_office_tab")

    with patch.object(nc_http, "office_token", return_value=None):
        resp = await client.post(
            "/storage/office/open", json={"path": "cr.docx"}, headers=headers
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "tab"
    assert body["url"] == "https://files.test/apps/richdocuments/direct/abc"
    assert nc.ocs.call_args.kwargs["json"] == {"fileId": 421}


async def test_office_refusals(client, nc):
    headers = await _login(client, "st_office_no")

    resp = await client.post(
        "/storage/office/open", json={"path": "photo.png"}, headers=headers
    )
    assert resp.status_code == 415

    nc.files.by_path.return_value = _node("cr.docx")
    with patch.object(
        nc_http, "office_token", side_effect=HTTPException(403, "Permission denied")
    ):
        resp = await client.post(
            "/storage/office/open", json={"path": "cr.docx"}, headers=headers
        )
    assert resp.status_code == 403
    nc.ocs.assert_not_called()  # a refusal isn't worked around


# --- the HTTP helpers ---


def test_open_stream_closes_and_maps_a_refusal():
    response = MagicMock(status_code=404)
    session = MagicMock()
    session.get.return_value = response

    with patch.object(nc_http.niquests, "Session", return_value=session):
        with pytest.raises(HTTPException) as e:
            nc_http.open_stream(("u", "p"), "http://nextcloud/x")

    assert e.value.status_code == 404
    response.close.assert_called_once()
    session.close.assert_called_once()
    assert session.get.call_args.kwargs["stream"] is True


@pytest.mark.parametrize(
    "status_code,body,expected",
    [
        (200, {"urlSrc": "http://c/cool.html?", "token": "t", "token_ttl": 9}, "data"),
        (500, {"error": "Failed to generate token"}, None),
        (200, {"urlSrc": "javascript:x", "token": "t", "token_ttl": 9}, None),
    ],
)
def test_office_token_returns_none_to_fall_back(status_code, body, expected):
    response = MagicMock(status_code=status_code)
    response.json.return_value = body
    session = MagicMock()
    session.__enter__.return_value.post.return_value = response

    with patch.object(nc_http.niquests, "Session", return_value=session):
        got = nc_http.office_token(("u", "p"), 1)

    assert got == (body if expected else None)


def test_office_token_raises_on_a_refusal():
    session = MagicMock()
    session.__enter__.return_value.post.return_value = MagicMock(status_code=403)

    with patch.object(nc_http.niquests, "Session", return_value=session):
        with pytest.raises(HTTPException) as e:
            nc_http.office_token(("u", "p"), 1)
    assert e.value.status_code == 403


_CREATORS = [
    {"app": "richdocuments", "extension": ".docx", "mimetypes": [
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ]},
    {"app": "richdocuments", "extension": ".xlsx", "mimetypes": [
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ]},
    {"app": "text", "extension": ".md", "mimetypes": ["text/markdown"]},
]


async def test_office_new_creates_from_the_empty_template(client, nc):
    created = _node("Compte rendu.docx", "application/msword", 790)
    created.user_path = "Bureau/Compte rendu.docx"
    created.etag = "e"
    created.info.last_modified = None
    created.info.permissions = "RGDNVW"
    # Nextcloud answers 404 for a name not taken yet.
    from nc_py_api._exceptions import NextcloudException

    nc.files.by_path.side_effect = [NextcloudException(404, "missing"), created]
    nc.ocs.side_effect = lambda method, url, **kw: _CREATORS if method == "GET" else {}
    headers = await _login(client, "st_new")

    resp = await client.post(
        "/storage/office/new",
        json={"dir": "Bureau", "name": "Compte rendu.docx", "kind": "document"},
        headers=headers,
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["path"] == "Bureau/Compte rendu.docx"
    post = nc.ocs.call_args_list[-1]
    assert post.args[:2] == ("POST", "/ocs/v2.php/apps/files/api/v1/templates/create")
    # The extension typed is not doubled.
    assert post.kwargs["json"]["filePath"] == "/Bureau/Compte rendu.docx"


async def test_office_new_refusals(client, nc):
    headers = await _login(client, "st_new_no")
    nc.ocs.return_value = _CREATORS
    nc.files.by_path.return_value = _node("x.docx")
    body = {"dir": "", "name": "x", "kind": "document"}
    taken = await client.post("/storage/office/new", json=body, headers=headers)
    assert taken.status_code == 409

    bad = await client.post(
        "/storage/office/new", json={**body, "name": "a/b"}, headers=headers
    )
    assert bad.status_code == 422

    # Office not installed: no creator for presentations here.
    none = await client.post(
        "/storage/office/new", json={**body, "kind": "presentation"}, headers=headers
    )
    assert none.status_code == 503
