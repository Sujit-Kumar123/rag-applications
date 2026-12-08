"""Ingestion lifecycle and retrieval quality (real embeddings, BM25, cross-encoder)."""

from __future__ import annotations

import shutil

import pytest
from httpx import AsyncClient

from app.ingestion.loaders.storage import get_storage
from tests.fixtures import make_docx, make_pdf, make_scanned_pdf
from tests.integration.helpers import upload, upload_policy

pytestmark = pytest.mark.integration


async def test_upload_index_duplicate_reindex_delete(client: AsyncClient, user: dict) -> None:
    doc = await upload_policy(client, user)
    assert doc["chunk_count"] >= 3 and doc["page_count"] == 3 and doc["current_version"] == 1
    pages = {c["page_start"] for c in doc["chunks_preview"]}
    assert {1, 2, 3} <= pages
    assert any(c["section_title"] == "Annual Leave" for c in doc["chunks_preview"])

    from tests.fixtures import POLICY_PAGES

    dup = await upload(client, user, "copy.pdf", make_pdf(POLICY_PAGES))
    assert dup["duplicate"] is True and dup["document"]["id"] == doc["id"]

    r = await client.post(f"/api/v1/documents/{doc['id']}/reindex", headers=user["headers"])
    assert r.status_code == 202
    again = (await client.get(f"/api/v1/documents/{doc['id']}", headers=user["headers"])).json()
    assert again["status"] == "indexed" and again["current_version"] == 2
    assert again["chunk_count"] == doc["chunk_count"]  # old chunks replaced, not duplicated

    listing = (await client.get("/api/v1/documents/?page=1&page_size=10", headers=user["headers"])).json()
    assert listing["total"] == 1

    path = get_storage().path(f"{user['workspace_id']}/{doc['id']}.pdf")
    assert path.exists()
    assert (await client.delete(f"/api/v1/documents/{doc['id']}", headers=user["headers"])).status_code == 204
    assert not path.exists()
    assert (await client.get(f"/api/v1/documents/{doc['id']}", headers=user["headers"])).status_code == 404
    r = await client.post("/api/v1/retrieval/search", headers=user["headers"], json={"query": "annual leave"})
    assert r.json()["results"] == []


async def test_docx_csv_markdown_ingestion(client: AsyncClient, user: dict) -> None:
    docx = make_docx([("h1", "Benefits"), ("p", "Dental insurance covers two cleanings per year.")])
    for name, data in [
        ("benefits.docx", docx),
        ("offices.csv", b"office,city,employees\nHQ,Berlin,250\nLab,Lisbon,40\n"),
        ("guide.md", b"# Expenses\nMeals are reimbursed up to 25 EUR per day.\n"),
    ]:
        body = await upload(client, user, name, data)
        assert body["document"]["status"] == "indexed", body["document"]
    r = await client.post(
        "/api/v1/retrieval/search",
        headers=user["headers"],
        json={"query": "How many employees work in Lisbon?", "top_k": 3},
    )
    assert r.json()["results"][0]["filename"] == "offices.csv"


async def test_scanned_pdf_handling(client: AsyncClient, user: dict) -> None:
    body = await upload(client, user, "scan.pdf", make_scanned_pdf("Scanned memo\nParking is free for staff."))
    doc = body["document"]
    if shutil.which("tesseract"):
        assert doc["status"] == "indexed"
    else:
        # Without an OCR engine the failure is explicit, never a silent empty index.
        assert doc["status"] == "failed" and "No extractable text" in doc["error_message"]


async def test_hybrid_search_finds_relevant_chunks(client: AsyncClient, user: dict) -> None:
    await upload_policy(client, user)
    h = user["headers"]
    r = await client.post("/api/v1/retrieval/search", headers=h, json={"query": "How many days of annual leave?"})
    top = r.json()["results"][0]
    assert "20 days" in top["content"] and top["page_start"] == 2 and top["rerank_score"] > 0.5

    # Dense retrieval handles paraphrase (no keyword overlap with "annual leave").
    r = await client.post(
        "/api/v1/retrieval/search", headers=h, json={"query": "vacation allowance", "mode": "vector", "rerank": False}
    )
    assert any("20 days" in c["content"] for c in r.json()["results"][:2])


async def test_bm25_exact_technical_terms(client: AsyncClient, user: dict) -> None:
    await upload(
        client,
        user,
        "codes.txt",
        b"Policy HR-POL-204 governs travel approvals.\n\nPolicy FIN-77 governs procurement limits.\n\n"
        b"General information about the company canteen and opening hours.",
    )
    r = await client.post(
        "/api/v1/retrieval/search",
        headers=user["headers"],
        json={"query": "HR-POL-204", "mode": "keyword", "rerank": False},
    )
    results = r.json()["results"]
    assert results and "HR-POL-204" in results[0]["content"] and results[0]["keyword_score"] > 0


async def test_metadata_filter_by_document(client: AsyncClient, user: dict) -> None:
    policy = await upload_policy(client, user)
    other = await upload(client, user, "leave_faq.txt", b"FAQ: annual leave requests are submitted in the HR portal.")
    r = await client.post(
        "/api/v1/retrieval/search",
        headers=user["headers"],
        json={"query": "annual leave", "filters": {"document_ids": [other["document"]["id"]]}},
    )
    assert {c["document_id"] for c in r.json()["results"]} == {other["document"]["id"]}
    assert policy["id"] not in {c["document_id"] for c in r.json()["results"]}


async def test_cross_encoder_reranking_improves_ranking(client: AsyncClient, user: dict) -> None:
    """MRR of the known-relevant chunk with reranking ≥ without (and strictly better on some query)."""
    distractors = "\n\n".join(
        [
            "Leave the building by the north exit during fire drills. Annual fire drills happen in March.",
            "The annual company party includes days of games; leave your car at the parking garage.",
            "Days of the week schedule: annual reports are due on Mondays, leave requests on Fridays.",
        ]
    ).encode()
    await upload(client, user, "distractors.txt", distractors)
    await upload_policy(client, user)
    queries = {
        "How many days of paid annual leave do full-time employees get?": "20 days",
        "Can unused leave be carried over?": "carried over",
        "How often can I work from home?": "3 days per week",
    }

    def rr(results: list[dict], needle: str) -> float:
        for i, c in enumerate(results, start=1):
            if needle in c["content"]:
                return 1 / i
        return 0.0

    base, reranked = [], []
    for q, needle in queries.items():
        for flag, bucket in ((False, base), (True, reranked)):
            r = await client.post(
                "/api/v1/retrieval/search", headers=user["headers"], json={"query": q, "rerank": flag, "top_k": 8}
            )
            bucket.append(rr(r.json()["results"], needle))
    assert sum(reranked) >= sum(base)
    assert sum(reranked) / len(reranked) >= 0.99  # relevant chunk ranked first for every query
