"""Run the evaluation suite end-to-end through the API and write a Markdown report.

Usage (from backend/, with PostgreSQL + Redis running and LLM credentials configured):

    python -m scripts.run_evaluation                      # native metrics
    python -m scripts.run_evaluation --frameworks ragas deepeval
    python -m scripts.run_evaluation --base-url http://localhost:8000   # against a running server

By default the FastAPI app runs in-process (background jobs inline), using the
database configured in .env. A dedicated evaluation account/workspace is used.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
DATA = BACKEND / "evaluation_data"
REPORT = BACKEND.parent / "docs" / "EVALUATION_REPORT.md"


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


async def main(args: argparse.Namespace) -> int:
    import httpx

    if args.base_url:
        client = httpx.AsyncClient(base_url=args.base_url, timeout=600)
    else:
        os.environ.setdefault("CELERY_TASK_ALWAYS_EAGER", "true")
        from app.main import app

        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://eval", timeout=600)

    async with client:
        creds = {"email": args.email, "password": args.password}
        r = await client.post("/api/v1/auth/login", json=creds)
        if r.status_code != 200:
            r = await client.post("/api/v1/auth/register", json={**creds, "full_name": "Evaluation Bot"})
            r.raise_for_status()
        token = r.json()["access_token"]
        auth = {"Authorization": f"Bearer {token}"}
        me = (await client.get("/api/v1/auth/me", headers=auth)).json()
        ws = me["workspaces"][0]["id"]
        h = {**auth, "X-Workspace-ID": ws}

        print(f"Workspace {ws}: uploading sample documents…")
        for path in sorted((DATA / "sample_docs").iterdir()):
            r = await client.post("/api/v1/documents/upload", headers=h, files={"file": (path.name, path.read_bytes())})
            r.raise_for_status()
            doc = r.json()["document"]
            for _ in range(120):
                doc = (await client.get(f"/api/v1/documents/{doc['id']}", headers=h)).json()
                if doc["status"] in ("indexed", "failed"):
                    break
                await asyncio.sleep(1)
            print(f"  {path.name}: {doc['status']} ({doc['chunk_count']} chunks)")

        spec = json.loads((DATA / "sample_dataset.json").read_text(encoding="utf-8"))
        existing = (await client.get("/api/v1/evaluation/datasets", headers=h)).json()
        dataset = next((d for d in existing if d["name"] == spec["name"]), None)
        if dataset is None:
            r = await client.post("/api/v1/evaluation/datasets", headers=h, json=spec)
            r.raise_for_status()
            dataset = r.json()

        print(f"Running evaluation ({len(spec['items'])} questions, frameworks={args.frameworks})…")
        r = await client.post(
            "/api/v1/evaluation/run",
            headers=h,
            json={"dataset_id": dataset["id"], "frameworks": args.frameworks, "run_async": False},
        )
        r.raise_for_status()
        run = r.json()
        if run["status"] != "completed":
            print("Evaluation failed:", run.get("error_message"))
            return 1

        bench: dict[str, Any] | None = None
        if not args.skip_detector:
            print("Benchmarking the hallucination detector…")
            r = await client.post("/api/v1/evaluation/detector-benchmark", headers=h)
            r.raise_for_status()
            bench = r.json()

    out_dir = DATA / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (out_dir / f"run_{stamp}.json").write_text(json.dumps({"run": run, "detector": bench}, indent=2), encoding="utf-8")
    write_report(run, bench, stamp)
    print(f"Report written to {REPORT}")
    return 0


def write_report(run: dict[str, Any], bench: dict[str, Any] | None, stamp: str) -> None:
    m = run["metrics"]
    cfg = run.get("config") or {}
    lines = [
        "# RAG Evaluation Report",
        "",
        f"Generated {stamp} from evaluation run `{run['id']}` over the `northwind-policies` dataset "
        f"({len(run['results'])} questions; see `backend/evaluation_data/`).",
        "",
        "## Retrieval",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {k} | {_fmt(v)} |" for k, v in m.get("retrieval", {}).items()],
        "",
        "## Generation",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {k} | {_fmt(v)} |" for k, v in m.get("generation", {}).items()],
        "",
        "## Operational",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {k} | {_fmt(v)} |" for k, v in m.get("operational", {}).items()],
        "",
    ]
    if m.get("frameworks"):
        lines += ["## Third-party frameworks", ""]
        for fw, vals in m["frameworks"].items():
            lines += [f"**{fw}**: " + ", ".join(f"{k}={_fmt(v)}" for k, v in vals.items()), ""]
    if bench:
        lines += [
            "## Hallucination detector (independent benchmark)",
            "",
            f"{bench['cases']} labelled claim/evidence pairs (`detector_benchmark.json`).",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| label accuracy (4-way) | {_fmt(bench['label_accuracy'])} |",
            f"| hallucination-flag precision | {_fmt(bench['hallucination_flag_precision'])} |",
            f"| hallucination-flag recall | {_fmt(bench['hallucination_flag_recall'])} |",
            f"| binary accuracy (bad vs ok) | {_fmt(bench['binary_accuracy'])} |",
            "",
        ]
        misses = [d for d in bench["details"] if d["expected"] != d["predicted"]]
        if misses:
            lines += ["Disagreements with the gold label:", ""]
            lines += [f"- “{d['claim']}” — expected `{d['expected']}`, predicted `{d['predicted']}`" for d in misses]
            lines += [""]
    lines += [
        "## Per-question results",
        "",
        "| # | Question | Confidence | Status | Faithfulness | Sources |",
        "|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(run["results"], start=1):
        lines.append(
            f"| {i} | {r['question']} | {r['confidence']} | {r['verification_status']} | "
            f"{_fmt(r['faithfulness_score'])} | {', '.join(r.get('retrieved_sources', [])[:3])} |"
        )
    lines += ["", "### Answers", ""]
    for i, r in enumerate(run["results"], start=1):
        answer = (r.get("answer") or "").replace("\n", " ")
        lines += [f"**{i}. {r['question']}**", "", f"> {answer}", ""]
    lines += [
        "## Configuration",
        "",
        "```json",
        json.dumps(cfg, indent=2),
        "```",
        "",
        "Notes: reranker scores and LLM verdicts are not calibrated probabilities; thresholds above were "
        "chosen for this corpus and should be re-tuned on a representative labelled set before production use.",
        "",
    ]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--frameworks", nargs="*", default=["native"])
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--email", default=os.environ.get("EVAL_EMAIL", "evaluation@example.com"))
    parser.add_argument("--password", default=os.environ.get("EVAL_PASSWORD", "Evaluation!Passw0rd"))
    parser.add_argument("--skip-detector", action="store_true")
    sys.exit(asyncio.run(main(parser.parse_args())))
