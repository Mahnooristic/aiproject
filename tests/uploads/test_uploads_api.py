"""Upload API against the REAL MongoDB (metadata in `uploads`, content in GridFS)."""
from __future__ import annotations

import asyncio
import hashlib

import httpx
import pytest

from app.modules.uploads import storage
from database import C

from ..auth.conftest import bearer, login, register
from . import samples
from .conftest import settle

pytestmark = pytest.mark.mongodb


async def user(api, role="student", verify=True):
    return await login(api, await register(api, role, verify=verify))


async def send(api, tokens, data: bytes, name: str, mime: str | None = "application/octet-stream", **fields):
    files = {"file": (name, data, mime)} if mime else {"file": (name, data)}
    return await api.post("/uploads", headers=bearer(tokens), files=files, data=fields)


@pytest.mark.parametrize("key", list(samples.ALL))
async def test_each_format_is_stored_with_metadata_and_content(api, db, key):
    name, factory, kind, mime = samples.ALL[key]
    data = factory()
    t = await user(api)
    r = await send(api, t, data, name, mime, source="share", source_app="com.whatsapp",
                   client_sha256=hashlib.sha256(data).hexdigest())
    assert r.status_code == 201, r.text
    out = r.json()["data"]
    # Phase 04: document validation starts immediately after the file is stored
    assert out["file_type"] == kind and out["status"] == "validating" and out["duplicate"] is False
    assert out["size_bytes"] == len(data) and out["sha256"] == hashlib.sha256(data).hexdigest()
    assert out["original_filename"] == name and out["source_app"] == "com.whatsapp" and out["content_stored"]
    raw = await db[C.UPLOADS].find_one({"_id": out["id"]})
    assert raw["user_id"] == t["user"]["id"] and raw["role"] == "student" and raw["declared_mime"] == mime
    assert raw["dedupe_key"] == f"{t['user']['id']}:{out['sha256']}"
    # the bytes in GridFS are exactly what was shared, and owner-scoped
    assert await storage.read_all(raw["gridfs_id"], user_id=t["user"]["id"]) == data
    gf = await db[storage.FILES].find_one({"_id": raw["gridfs_id"]})
    assert gf["metadata"] == {"user_id": t["user"]["id"], "upload_id": out["id"], "sha256": out["sha256"],
                              "content_type": out["mime_type"]}
    assert gf["filename"].startswith(out["id"])  # stored under the generated id, never the shared name
    await settle(api)
    final = (await api.get(f"/uploads/{out['id']}", headers=bearer(t))).json()["data"]
    # Phase 05: a valid timetable continues to extraction in the same background job
    assert final["status"] in ("extracted", "needs_review", "invalid") and final["validation"]["steps"]


async def test_real_80_page_timetable_pdf_round_trip(api, db):
    data = samples.pdf()
    t = await user(api, "faculty")
    r = await send(api, t, data, "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf", "application/pdf")
    assert r.status_code == 201
    raw = await db[C.UPLOADS].find_one({"_id": r.json()["data"]["id"]})
    assert raw["role"] == "faculty" and raw["size_bytes"] == 598478
    assert hashlib.sha256(await storage.read_all(raw["gridfs_id"], user_id=t["user"]["id"])).hexdigest() == \
        hashlib.sha256(data).hexdigest()
    chunks = await db[storage.CHUNKS].count_documents({"files_id": raw["gridfs_id"]})
    assert chunks == -(-len(data) // storage.CHUNK_SIZE)


async def test_rejected_files_are_never_stored(api, db):
    t = await user(api)
    cases = [
        (samples.windows_exe(), "timetable.pdf", "application/pdf", 415, "content_mismatch"),
        (samples.docx_like(), "timetable.xlsx", None, 415, "content_mismatch"),
        (b"just text", "notes.txt", "text/plain", 415, "unsupported_file_type"),
        (samples.pdf()[:200_000], "cut.pdf", "application/pdf", 422, "corrupt_file"),
        (b"", "empty.pdf", "application/pdf", 400, "empty_file"),
    ]
    for data, name, mime, status, code in cases:
        r = await send(api, t, data, name, mime)
        assert (r.status_code, r.json()["error"]["code"]) == (status, code), (name, r.text)
        assert r.json()["error"]["message"]  # user-facing reason
    assert await db[C.UPLOADS].count_documents({}) == 0
    assert await db[storage.FILES].count_documents({}) == 0


async def test_duplicate_detection_is_per_user(api, db):
    data = samples.xlsx()
    a, b = await user(api), await user(api, "faculty")
    r1 = await send(api, a, data, "timetable.xlsx")
    r2 = await send(api, a, data, "renamed copy.xlsx", source="open_with")
    assert r1.status_code == 201 and r2.status_code == 200
    assert r2.json()["data"]["duplicate"] is True and r2.json()["data"]["id"] == r1.json()["data"]["id"]
    assert r2.json()["data"]["original_filename"] == "timetable.xlsx"  # the existing upload
    # another user sharing the same file gets their own, separate upload
    r3 = await send(api, b, data, "timetable.xlsx")
    assert r3.status_code == 201 and r3.json()["data"]["id"] != r1.json()["data"]["id"]
    assert await db[C.UPLOADS].count_documents({}) == 2 and await db[storage.FILES].count_documents({}) == 2


async def test_concurrent_identical_uploads_store_one_copy(api, db):
    data = samples.png(seed=7)
    t = await user(api)
    rs = await asyncio.gather(*[send(api, t, data, f"shot{i}.png", "image/png") for i in range(6)])
    assert sorted(r.status_code for r in rs) == [200] * 5 + [201], [r.text for r in rs]
    assert len({r.json()["data"]["id"] for r in rs}) == 1
    assert await db[C.UPLOADS].count_documents({}) == 1
    assert await db[storage.FILES].count_documents({}) == 1  # losers' content was removed
    assert await db[storage.CHUNKS].count_documents({}) == -(-len(data) // storage.CHUNK_SIZE)


async def test_client_checksum_mismatch_is_rejected(api, db):
    t = await user(api)
    r = await send(api, t, samples.csv(), "t.csv", "text/csv", client_sha256="0" * 64)
    assert r.status_code == 400 and r.json()["error"]["code"] == "integrity_mismatch"
    r = await send(api, t, samples.csv(), "t.csv", "text/csv", client_sha256="not-a-hash")
    assert r.status_code == 422
    assert await db[C.UPLOADS].count_documents({}) == 0


async def test_unsafe_names_and_source_app_are_sanitised(api, db):
    t = await user(api)
    r = await send(api, t, samples.jpeg(), "../../../data/data/pk.edu.smarttimetable/x‮gpj.jpg", "image/jpeg",
                   source_app="com.whatsapp; DROP TABLE")
    out = r.json()["data"]
    assert r.status_code == 201 and "/" not in out["original_filename"] and "‮" not in out["original_filename"]
    assert out["source_app"] is None
    r = await send(api, t, samples.jpeg(seed=3), "IMG-20261212-WA0002", "image/jpeg")
    assert r.json()["data"]["original_filename"] == "IMG-20261212-WA0002.jpg"  # extension added from content


async def test_ownership_isolation(api):
    a, b = await user(api), await user(api)
    up = (await send(api, a, samples.pdf(), "a.pdf", "application/pdf")).json()["data"]
    assert (await api.get(f"/uploads/{up['id']}", headers=bearer(a))).status_code == 200
    r = await api.get(f"/uploads/{up['id']}", headers=bearer(b))
    assert r.status_code == 404 and r.json()["error"]["code"] == "upload_not_found"  # no existence leak
    assert (await api.post(f"/uploads/{up['id']}/cancel", headers=bearer(b))).status_code == 404
    assert (await api.get("/uploads", headers=bearer(b))).json()["data"]["items"] == []
    items = (await api.get("/uploads", headers=bearer(a))).json()["data"]["items"]
    assert [i["id"] for i in items] == [up["id"]]
    # the owner cannot be chosen by the client
    r = await send(api, b, samples.png(), "b.png", "image/png", user_id=a["user"]["id"])
    assert r.status_code in (201, 400)
    if r.status_code == 201:
        assert (await api.get(f"/uploads/{r.json()['data']['id']}", headers=bearer(a))).status_code == 404


async def test_requires_authentication_and_verified_email(api, db):
    r = await api.post("/uploads", files={"file": ("t.pdf", samples.small_pdf(), "application/pdf")})
    assert r.status_code == 401
    unverified = await user(api, verify=False)
    r = await send(api, unverified, samples.small_pdf(), "t.pdf", "application/pdf")
    assert r.status_code == 403 and r.json()["error"]["code"] == "email_not_verified"
    for path in ("/uploads", "/uploads/x"):
        assert (await api.get(path)).status_code == 401
    assert await db[C.UPLOADS].count_documents({}) == 0


async def test_one_file_per_request_and_form_errors(api, db):
    t = await user(api)
    files = [("file", ("a.png", samples.png(), "image/png")), ("file", ("b.png", samples.png(seed=2), "image/png"))]
    r = await api.post("/uploads", headers=bearer(t), files=files)
    assert r.status_code == 400 and r.json()["error"]["code"] == "too_many_files"
    r = await api.post("/uploads", headers=bearer(t), data={"source": "share"})
    assert r.status_code in (415, 422)
    r = await api.post("/uploads", headers=bearer(t), json={"file": "x"})
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_media_type"
    r = await send(api, t, samples.png(), "a.png", "image/png", source="watch_folder")
    assert r.status_code == 422
    assert await db[C.UPLOADS].count_documents({}) == 0


async def test_cancel_deletes_content_and_allows_reupload(api, db):
    t = await user(api)
    data = samples.xls()
    up = (await send(api, t, data, "t.xls", "application/vnd.ms-excel")).json()["data"]
    gridfs_id = (await db[C.UPLOADS].find_one({"_id": up["id"]}))["gridfs_id"]
    r = await api.post(f"/uploads/{up['id']}/cancel", headers=bearer(t))
    assert r.status_code == 200 and r.json()["data"]["status"] == "cancelled"
    assert r.json()["data"]["content_stored"] is False and r.json()["data"]["cancelled_at"]
    assert await db[storage.FILES].count_documents({"_id": gridfs_id}) == 0
    assert await db[storage.CHUNKS].count_documents({"files_id": gridfs_id}) == 0
    assert (await api.post(f"/uploads/{up['id']}/cancel", headers=bearer(t))).status_code == 200  # idempotent
    raw = await db[C.UPLOADS].find_one({"_id": up["id"]})
    assert "dedupe_key" not in raw  # metadata kept for history, no longer blocks a re-share
    again = await send(api, t, data, "t.xls", "application/vnd.ms-excel")
    assert again.status_code == 201 and again.json()["data"]["id"] != up["id"]


async def test_only_received_or_processing_can_be_cancelled(api, db):
    t = await user(api)
    up = (await send(api, t, samples.csv(), "t.csv", "text/csv")).json()["data"]
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": {"status": "extracted"}})  # as Phase 04 will
    r = await api.post(f"/uploads/{up['id']}/cancel", headers=bearer(t))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_cancellable"


async def test_account_deletion_removes_uploads_and_file_content(api, db):
    a, b = await user(api), await user(api)
    for i, factory in enumerate((samples.pdf, samples.png, samples.xlsx)):
        await send(api, a, factory(), f"f{i}", None)
    keep = (await send(api, b, samples.jpeg(), "b.jpg", "image/jpeg")).json()["data"]
    r = await api.request("DELETE", "/users/me", headers=bearer(a), json={"password": "Timetable2026"})
    assert r.status_code == 200, r.text
    assert await db[C.UPLOADS].count_documents({"user_id": a["user"]["id"]}) == 0
    assert await db[storage.FILES].count_documents({"metadata.user_id": a["user"]["id"]}) == 0
    assert await db[storage.CHUNKS].count_documents({}) == await db[storage.CHUNKS].count_documents(
        {"files_id": (await db[C.UPLOADS].find_one({"_id": keep["id"]}))["gridfs_id"]})  # no orphan chunks
    assert (await api.get(f"/uploads/{keep['id']}", headers=bearer(b))).status_code == 200  # other user intact


async def test_list_returns_newest_first_with_limits(api):
    t = await user(api)
    ids = [(await send(api, t, samples.png(seed=i), f"p{i}.png", "image/png")).json()["data"]["id"] for i in range(3)]
    data = (await api.get("/uploads?limit=2", headers=bearer(t))).json()["data"]
    assert [i["id"] for i in data["items"]] == ids[::-1][:2]
    assert data["limits"] == {"max_bytes": 25 * 1024 * 1024,
                              "extensions": ["csv", "jpeg", "jpg", "pdf", "png", "xls", "xlsx"]}


async def test_size_limit_with_and_without_content_length(api, db):
    t = await user(api)
    limit = 25 * 1024 * 1024
    big = samples.pdf() + b"0" * (limit + 1 - len(samples.pdf()))
    # 1) declared Content-Length above the limit: refused before the body is read
    r = await send(api, t, big, "big.pdf", "application/pdf")
    assert r.status_code == 413 and r.json()["error"]["code"] == "file_too_large"
    # 2) chunked transfer without Content-Length: stopped while streaming
    boundary = "stA9boundary"
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"big.pdf\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()

    consumed = {"bytes": 0}
    big = big + b"0" * (20 * 1024 * 1024)  # 45 MiB in total: the server must stop long before the end

    async def body():
        for part in [head] + [big[i:i + 1024 * 1024] for i in range(0, len(big), 1024 * 1024)] + [tail]:
            consumed["bytes"] += len(part)
            yield part

    req = api.build_request("POST", "/uploads", headers={**bearer(t),
                            "Content-Type": f"multipart/form-data; boundary={boundary}"}, content=body())
    assert "content-length" not in {k.lower() for k in req.headers}
    r = await api.send(req)
    assert r.status_code == 413 and r.json()["error"]["code"] == "file_too_large", r.text
    from app.core.bodylimit import MULTIPART_OVERHEAD
    assert consumed["bytes"] <= limit + MULTIPART_OVERHEAD + 2 * 1024 * 1024  # stopped while streaming
    # 3) exactly at the limit (with the multipart envelope) is accepted
    at_limit = samples.pdf()[:-6] + b"0" * (limit - len(samples.pdf())) + samples.pdf()[-6:]
    assert len(at_limit) == limit
    r = await send(api, t, at_limit, "max.pdf", "application/pdf")
    assert r.status_code == 201, r.text
    assert await db[C.UPLOADS].count_documents({}) == 1


async def test_json_endpoints_have_a_small_body_limit(api):
    r = await api.post("/auth/login", content=b"{" + b" " * (1024 * 1024 + 10) + b"}",
                       headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


async def test_upload_rate_limit(api):
    api.app.state.settings.rate_limit_enabled = True
    try:
        t = await user(api)
        codes = []
        for i in range(31):
            codes.append((await send(api, t, samples.csv() + f"{i},x\r\n".encode(), f"t{i}.csv", "text/csv")).status_code)
        assert codes[:30] == [201] * 30 and codes[30] == 429
    finally:
        api.app.state.settings.rate_limit_enabled = False


async def test_status_endpoint_shape_for_processing_screen(api):
    t = await user(api)
    up = (await send(api, t, samples.pdf(), "a.pdf", "application/pdf")).json()["data"]
    await settle(api)
    got = (await api.get(f"/uploads/{up['id']}", headers=bearer(t))).json()["data"]
    same = {"id", "original_filename", "file_type", "mime_type", "size_bytes", "sha256", "source", "created_at"}
    assert {k: got[k] for k in same} == {k: up[k] for k in same}
    assert got["status"] == "extracted" and got["activatable"] is True and got["duplicate"] is False
    assert got["extraction"]["validation_passed"] is True and got["extraction_progress"] is None


async def test_upload_over_real_http_with_streaming_client(api):
    """Same request the phone makes, through httpx's multipart encoder from a file on disk."""
    import tempfile

    t = await user(api)
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(samples.pdf())
        f.flush()
        with open(f.name, "rb") as fh:
            r = await api.post("/uploads", headers=bearer(t), files={"file": ("tt.pdf", fh, "application/pdf")})
    assert r.status_code == 201
    assert isinstance(api, httpx.AsyncClient)
