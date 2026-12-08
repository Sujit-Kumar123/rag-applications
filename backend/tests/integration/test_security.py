"""Authentication, RBAC, workspace isolation and upload security."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.config import get_settings
from tests.conftest import register
from tests.integration.helpers import upload, upload_policy

pytestmark = pytest.mark.integration


async def test_register_login_me(client: AsyncClient) -> None:
    u = await register(client)
    r = await client.post("/api/v1/auth/login", json={"email": u["email"], "password": "Str0ng!Passw0rd"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer"
    r = await client.post("/api/v1/auth/login", json={"email": u["email"], "password": "wrong-password-1A!"})
    assert r.status_code == 401
    r = await client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "Str0ng!Passw0rd"})
    assert r.status_code == 401


async def test_weak_password_and_duplicate_email_rejected(client: AsyncClient) -> None:
    r = await client.post("/api/v1/auth/register", json={"email": "weak@example.com", "password": "alllowercase"})
    assert r.status_code == 422
    u = await register(client)
    r = await client.post("/api/v1/auth/register", json={"email": u["email"], "password": "Str0ng!Passw0rd"})
    assert r.status_code == 409


async def test_authentication_required_and_bad_tokens(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    r = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not.a.jwt"})
    assert r.status_code == 401
    import jwt

    forged = jwt.encode({"sub": "00000000-0000-0000-0000-000000000000", "type": "access"}, "wrong", algorithm="HS256")
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"})).status_code == 401


async def test_workspace_header_required_and_membership_enforced(client: AsyncClient, user: dict) -> None:
    other = await register(client)
    r = await client.get("/api/v1/documents/", headers={"Authorization": user["headers"]["Authorization"]})
    assert r.status_code == 422
    r = await client.get(
        "/api/v1/documents/",
        headers={"Authorization": user["headers"]["Authorization"], "X-Workspace-ID": other["workspace_id"]},
    )
    assert r.status_code == 403


async def test_cross_workspace_document_access_is_prevented(client: AsyncClient, user: dict, llm_double) -> None:
    doc = await upload_policy(client, user)
    attacker = await register(client)
    h = attacker["headers"]
    assert (await client.get(f"/api/v1/documents/{doc['id']}", headers=h)).status_code == 404
    assert (await client.get(f"/api/v1/documents/{doc['id']}/file", headers=h)).status_code == 404
    assert (await client.delete(f"/api/v1/documents/{doc['id']}", headers=h)).status_code == 404
    assert (await client.post(f"/api/v1/documents/{doc['id']}/reindex", headers=h)).status_code == 404

    # Retrieval in the attacker's workspace never returns the victim's chunks...
    r = await client.post("/api/v1/retrieval/search", headers=h, json={"query": "annual leave days", "rerank": False})
    assert r.status_code == 200 and r.json()["results"] == []
    # ...not even when chunk ids are supplied directly.
    victim_chunks = (await client.get(f"/api/v1/documents/{doc['id']}", headers=user["headers"])).json()[
        "chunks_preview"
    ]
    r = await client.post(
        "/api/v1/retrieval/rerank", headers=h, json={"query": "leave", "chunk_ids": [c["id"] for c in victim_chunks]}
    )
    assert r.status_code == 200 and r.json()["results"] == []
    # The chat pipeline abstains instead of leaking.
    r = await client.post("/api/v1/chat/query", headers=h, json={"question": "How many days of annual leave?"})
    assert r.json()["verification_status"] == "insufficient_evidence" and r.json()["citations"] == []


async def test_viewer_cannot_modify_documents(client: AsyncClient, user: dict) -> None:
    viewer = await register(client)
    r = await client.post(
        f"/api/v1/auth/workspaces/{user['workspace_id']}/members",
        headers=user["headers"],
        json={"email": viewer["email"], "role": "viewer"},
    )
    assert r.status_code == 204
    h = {"Authorization": viewer["headers"]["Authorization"], "X-Workspace-ID": user["workspace_id"]}
    assert (await client.get("/api/v1/documents/", headers=h)).status_code == 200
    r = await client.post(
        "/api/v1/documents/upload", headers=h, files={"file": ("a.txt", b"hello world", "text/plain")}
    )
    assert r.status_code == 403
    # Non-owners cannot manage members.
    r = await client.post(
        f"/api/v1/auth/workspaces/{user['workspace_id']}/members",
        headers=h,
        json={"email": viewer["email"], "role": "owner"},
    )
    assert r.status_code == 403


async def test_admin_endpoints_require_admin(client: AsyncClient, user: dict) -> None:
    r = await client.get("/api/v1/admin/stats", headers=user["headers"])
    if user["user"]["role"] == "admin":
        assert r.status_code == 200
    else:
        assert r.status_code == 403


async def test_upload_validation(client: AsyncClient, user: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    h = user["headers"]
    r = await client.post(
        "/api/v1/documents/upload", headers=h, files={"file": ("x.pdf", b"MZ\x90\x00binary", "application/pdf")}
    )
    assert r.status_code == 415
    r = await client.post("/api/v1/documents/upload", headers=h, files={"file": ("x.exe", b"hello", "text/plain")})
    assert r.status_code == 415
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    r = await client.post("/api/v1/documents/upload", headers=h, files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 413


async def test_sql_injection_payloads_are_inert(client: AsyncClient, user: dict, llm_double) -> None:
    await upload_policy(client, user)
    for payload in ["'; DROP TABLE documents; --", "leave' OR '1'='1", "\\'); DELETE FROM users; --", "a & b | !c"]:
        for mode in ("hybrid", "keyword", "vector"):
            r = await client.post(
                "/api/v1/retrieval/search",
                headers=user["headers"],
                json={"query": payload, "mode": mode, "rerank": False},
            )
            assert r.status_code == 200, r.text
    assert (await client.get("/api/v1/documents/", headers=user["headers"])).json()["total"] == 1


async def test_rate_limiting(client: AsyncClient, user: dict, llm_double, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_chat_per_minute", 2)
    codes = []
    for _ in range(3):
        r = await client.post("/api/v1/chat/query", headers=user["headers"], json={"question": "anything?"})
        codes.append(r.status_code)
    assert codes[-1] == 429 and "Retry-After" in r.headers


async def test_audit_log_records_document_actions(client: AsyncClient, user: dict) -> None:
    body = await upload(client, user, "notes.txt", b"Audit trail test document with enough text to index.")
    await client.delete(f"/api/v1/documents/{body['document']['id']}", headers=user["headers"])
    from sqlalchemy import select

    from app.database import get_sessionmaker
    from app.models import AuditLog

    async with get_sessionmaker()() as s:
        actions = set(await s.scalars(select(AuditLog.action).where(AuditLog.resource_id == body["document"]["id"])))
    assert {"document.upload", "document.delete"} <= actions


async def test_security_headers(client: AsyncClient) -> None:
    r = await client.get("/health/live")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    assert "X-Request-ID" in r.headers
