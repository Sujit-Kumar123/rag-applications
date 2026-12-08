from __future__ import annotations

from httpx import AsyncClient

from tests.fixtures import POLICY_PAGES, make_pdf


async def upload(client: AsyncClient, user: dict, filename: str, data: bytes, **form: str) -> dict:
    r = await client.post(
        "/api/v1/documents/upload",
        headers=user["headers"],
        files={"file": (filename, data, "application/octet-stream")},
        data=form,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    # Eager mode: ingestion ran as a background task before the response completed.
    doc = await client.get(f"/api/v1/documents/{body['document']['id']}", headers=user["headers"])
    body["document"] = doc.json()
    return body


async def upload_policy(client: AsyncClient, user: dict) -> dict:
    body = await upload(client, user, "employee_policy.pdf", make_pdf(POLICY_PAGES))
    assert body["document"]["status"] == "indexed", body["document"]
    return body["document"]


async def ask(client: AsyncClient, user: dict, question: str, **extra: object) -> dict:
    r = await client.post("/api/v1/chat/query", headers=user["headers"], json={"question": question, **extra})
    assert r.status_code == 200, r.text
    return r.json()
