from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import openstack
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.common.activity_recorder import rec
from app.api.common.owner_check import native_resource_read_failure
from app.api.deps import CacheMode, cache_mode, get_os_conn, get_token_info
from app.models.storage import CreateShareSnapshotRequest, ShareSnapshotInfo, ShareSnapshotRevertRequest
from app.services import manila
from app.services.cache import cached_call, invalidate, ttl_fast

router = APIRouter()


@router.get("", response_model=list[ShareSnapshotInfo])
async def list_share_snapshots(
    share_id: str | None = Query(None),
    conn: openstack.connection.Connection = Depends(get_os_conn),
    cm: CacheMode = Depends(cache_mode),
):
    pid = conn._afterglow_project_id
    cache_key = (
        f"afterglow:manila:{pid}:share_snapshots"
        if not share_id
        else f"afterglow:manila:{pid}:share_snapshots:{share_id}"
    )
    try:
        return await cached_call(
            cache_key,
            ttl_fast(),
            lambda: [_normalize_snapshot(s) for s in manila.list_share_snapshots(conn, share_id)],
            enabled=cm.enabled,
            refresh=cm.refresh,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="스냅샷 목록 조회 실패")


@router.post("", response_model=ShareSnapshotInfo, status_code=201)
async def create_share_snapshot(
    req: CreateShareSnapshotRequest,
    conn: openstack.connection.Connection = Depends(get_os_conn),
    token_info: dict = Depends(get_token_info),
):
    pid = conn._afterglow_project_id
    try:
        result = await asyncio.to_thread(manila.create_share_snapshot, conn, req.share_id, req.name, req.description)
        await invalidate(f"afterglow:manila:{pid}:share_snapshots")
        await rec(
            token_info,
            conn,
            resource_type="share_snapshot",
            action="share_snapshot.create",
            status="success",
            resource_name=req.name,
            extra={"share_id": req.share_id},
        )
        return _normalize_snapshot(result)
    except Exception as e:
        await rec(
            token_info,
            conn,
            resource_type="share_snapshot",
            action="share_snapshot.create",
            status="failed",
            resource_name=req.name,
            error_message=str(e)[:500],
        )
        raise HTTPException(status_code=500, detail="스냅샷 생성 실패")


@router.get("/{snapshot_id}", response_model=ShareSnapshotInfo)
async def get_share_snapshot(
    snapshot_id: str,
    conn: openstack.connection.Connection = Depends(get_os_conn),
):
    try:
        result = await asyncio.to_thread(manila.get_share_snapshot, conn, snapshot_id)
        return _normalize_snapshot(result)
    except Exception as exc:
        raise native_resource_read_failure(
            exc, not_found_detail="스냅샷을 찾을 수 없음", unavailable_detail="스냅샷 상태를 확인할 수 없습니다"
        ) from exc


@router.post("/{snapshot_id}/revert", status_code=204)
async def revert_to_snapshot(
    snapshot_id: str,
    req: ShareSnapshotRevertRequest,
    conn: openstack.connection.Connection = Depends(get_os_conn),
    token_info: dict = Depends(get_token_info),
):
    pid = conn._afterglow_project_id
    try:
        await asyncio.to_thread(manila.revert_to_snapshot, conn, req.share_id, snapshot_id)
        await invalidate(f"afterglow:manila:{pid}:share_snapshots")
        await invalidate(f"afterglow:manila:{pid}:share_snapshots:{req.share_id}")
        await rec(
            token_info,
            conn,
            resource_type="share_snapshot",
            action="share_snapshot.revert",
            status="success",
            resource_id=snapshot_id,
            extra={"share_id": req.share_id},
        )
    except Exception as e:
        await rec(
            token_info,
            conn,
            resource_type="share_snapshot",
            action="share_snapshot.revert",
            status="failed",
            resource_id=snapshot_id,
            error_message=str(e)[:500],
        )
        raise HTTPException(status_code=500, detail="스냅샷 복원 실패")


@router.delete("/{snapshot_id}", status_code=204)
async def delete_share_snapshot(
    snapshot_id: str,
    conn: openstack.connection.Connection = Depends(get_os_conn),
    token_info: dict = Depends(get_token_info),
):
    pid = conn._afterglow_project_id
    try:
        await asyncio.to_thread(manila.delete_share_snapshot, conn, snapshot_id)
        await invalidate(f"afterglow:manila:{pid}:share_snapshots")
        await rec(
            token_info,
            conn,
            resource_type="share_snapshot",
            action="share_snapshot.delete",
            status="success",
            resource_id=snapshot_id,
        )
    except Exception as e:
        await rec(
            token_info,
            conn,
            resource_type="share_snapshot",
            action="share_snapshot.delete",
            status="failed",
            resource_id=snapshot_id,
            error_message=str(e)[:500],
        )
        raise HTTPException(status_code=500, detail="스냅샷 삭제 실패")


def _normalize_snapshot(s: dict) -> dict:
    return {
        "id": s.get("id", ""),
        "name": s.get("name", ""),
        "status": s.get("status", ""),
        "share_id": s.get("share_id", ""),
        "size": s.get("size", 0),
        "description": s.get("description"),
        "created_at": str(s.get("created_at")) if s.get("created_at") else None,
    }
