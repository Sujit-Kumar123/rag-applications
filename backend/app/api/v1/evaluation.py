from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.auth.dependencies import DbSession, WorkspaceEditor, WorkspaceViewer
from app.models import EvaluationDataset, EvaluationRun
from app.schemas.api import EvalDatasetCreate, EvalDatasetOut, EvalRunOut, EvalRunRequest, EvalRunSummary
from app.schemas.common import Page
from app.services.audit import record_audit
from app.services.evaluation_service import EvaluationService, run_detector_benchmark
from app.tasks.dispatch import dispatch_evaluation
from app.utils.errors import ConflictError, NotFoundError

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


@router.post("/datasets", response_model=EvalDatasetOut, status_code=status.HTTP_201_CREATED)
async def create_dataset(body: EvalDatasetCreate, ctx: WorkspaceEditor, session: DbSession) -> EvalDatasetOut:
    ds = EvaluationDataset(
        workspace_id=ctx.workspace_id,
        name=body.name,
        description=body.description,
        items=[i.model_dump() for i in body.items],
    )
    session.add(ds)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("A dataset with this name already exists") from exc
    await session.refresh(ds)
    return EvalDatasetOut.model_validate(ds)


@router.get("/datasets", response_model=list[EvalDatasetOut])
async def list_datasets(ctx: WorkspaceViewer, session: DbSession) -> list[EvalDatasetOut]:
    rows = await session.scalars(
        select(EvaluationDataset)
        .where(EvaluationDataset.workspace_id == ctx.workspace_id)
        .order_by(EvaluationDataset.created_at.desc())
    )
    return [EvalDatasetOut.model_validate(d) for d in rows]


@router.post("/run", response_model=EvalRunOut, status_code=status.HTTP_202_ACCEPTED)
async def run_evaluation(
    body: EvalRunRequest, ctx: WorkspaceEditor, session: DbSession, background: BackgroundTasks
) -> EvalRunOut:
    service = EvaluationService(session)
    run = await service.create_run(ctx.workspace_id, body.dataset_id, body.frameworks, ctx.user.id)
    record_audit(
        session,
        "evaluation.run",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace_id,
        resource_type="evaluation_run",
        resource_id=run.id,
    )
    await session.commit()
    if body.run_async:
        dispatch_evaluation(run.id, background)
    else:
        run = await service.execute_run(run.id)
    await session.refresh(run)
    return EvalRunOut.model_validate(run)


@router.get("/results", response_model=Page[EvalRunSummary])
async def list_results(
    ctx: WorkspaceViewer,
    session: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[EvalRunSummary]:
    base = select(EvaluationRun).where(EvaluationRun.workspace_id == ctx.workspace_id)
    total = await session.scalar(select(func.count()).select_from(base.subquery()))
    rows = await session.scalars(
        base.order_by(EvaluationRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return Page(
        items=[EvalRunSummary.model_validate(r) for r in rows], total=int(total or 0), page=page, page_size=page_size
    )


@router.get("/results/{run_id}", response_model=EvalRunOut)
async def get_result(run_id: uuid.UUID, ctx: WorkspaceViewer, session: DbSession) -> EvalRunOut:
    run = await session.scalar(
        select(EvaluationRun).where(EvaluationRun.id == run_id, EvaluationRun.workspace_id == ctx.workspace_id)
    )
    if run is None:
        raise NotFoundError("Evaluation run not found")
    return EvalRunOut.model_validate(run)


@router.get("/metrics")
async def metrics(ctx: WorkspaceViewer, session: DbSession) -> dict[str, Any]:
    """Latest completed evaluation-run metrics plus live operational metrics."""
    latest = await session.scalar(
        select(EvaluationRun)
        .where(EvaluationRun.workspace_id == ctx.workspace_id, EvaluationRun.status == "completed")
        .order_by(EvaluationRun.completed_at.desc())
        .limit(1)
    )
    live = await EvaluationService(session).operational_metrics(ctx.workspace_id)
    run_metrics = latest.metrics if latest else {}
    return {
        "latest_run_id": str(latest.id) if latest else None,
        "retrieval": run_metrics.get("retrieval", {}),
        "generation": run_metrics.get("generation", {}),
        "operational": {**run_metrics.get("operational", {}), "live": live},
        "frameworks": run_metrics.get("frameworks", {}),
    }


@router.post("/detector-benchmark")
async def detector_benchmark(ctx: WorkspaceEditor) -> dict[str, Any]:
    """Independently evaluates the hallucination detector on a labelled claim/evidence set."""
    return await run_detector_benchmark()
