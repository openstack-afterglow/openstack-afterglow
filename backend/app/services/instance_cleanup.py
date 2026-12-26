"""Shared instance deletion and exact Manila grant lifecycle."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging

from fastapi import HTTPException

from app.api.common.owner_check import assert_project_resource_owner
from app.models.compute import InstanceInfo
from app.services import cinder, keystone, manila, neutron, nova
from app.services.layer_consume_resources import value

STORAGE_RULE_OWNER = "afterglow_instance_id"
_logger = logging.getLogger(__name__)


def storage_grant_key(share_id: str) -> str:
    return manila.INSTANCE_STORAGE_GRANT_PREFIX + hashlib.sha256(share_id.encode()).hexdigest()


def storage_grants(server) -> dict[str, dict]:
    grants = {}
    for key, encoded in (value(server, "metadata") or {}).items():
        if not key.startswith(manila.INSTANCE_STORAGE_GRANT_PREFIX):
            continue
        try:
            grant = json.loads(encoded)
            if (
                not isinstance(grant, dict)
                or set(grant) != {"s", "i", "t", "a", "l", "m"}
                or not all(isinstance(grant[k], str) and grant[k] for k in ("s", "i", "t", "a", "l"))
                or not isinstance(grant["m"], bool)
                or grant["t"] not in {"ip", "cephx"}
                or grant["l"] not in {"ro", "rw"}
                or key != storage_grant_key(grant["s"])
            ):
                raise ValueError
            grants[grant["s"]] = grant
        except (ValueError, TypeError):
            raise HTTPException(status_code=409, detail="스토리지 접근 연결 메타데이터가 올바르지 않습니다") from None
    return grants


async def storage_share(conn, share_id: str, token_info: dict, *, run_sdk=asyncio.to_thread):
    try:
        share = await run_sdk(manila.get_file_storage, conn, share_id)
    except Exception:
        raise HTTPException(status_code=502, detail="파일 스토리지를 조회할 수 없습니다") from None
    # Public visibility is not share management authority.
    assert_project_resource_owner(share, conn, token_info, not_found_detail="파일 스토리지 관리 권한이 없습니다")
    if share.share_proto not in {"NFS", "CEPHFS"}:
        raise HTTPException(status_code=422, detail="NFS 또는 CephFS 접근 규칙만 지원합니다")
    return share


def storage_rule_matches(rule: dict, grant: dict, instance_id: str) -> bool:
    return (
        rule.get("id") == grant["i"]
        and rule.get("access_type") == grant["t"]
        and rule.get("access_to") == grant["a"]
        and rule.get("access_level") == grant["l"]
        and (not grant["m"] or (rule.get("metadata") or {}).get(STORAGE_RULE_OWNER) == instance_id)
    )


async def revoke_instance_storage_grants(
    conn, instance_id: str, server, authority, *, run_sdk=asyncio.to_thread
) -> None:
    from app.services.palimpsest_catalog_cleanup import revoke_before_instance_delete

    try:
        await revoke_before_instance_delete(conn, instance_id, server, authority)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            409, "Catalog grant cleanup could not be confirmed; instance deletion was not submitted"
        ) from exc
    token_info = authority if isinstance(authority, dict) else {}
    for share_id, grant in storage_grants(server).items():
        if grant["m"]:
            await revoke_storage_grant(conn, instance_id, share_id, grant, token_info, run_sdk=run_sdk)


async def revoke_storage_grant(
    conn, instance_id: str, share_id: str, grant: dict, token_info: dict, *, run_sdk=asyncio.to_thread
) -> None:
    """Shared exact managed-rule lifecycle for revoke and instance deletion cleanup."""
    if not grant["m"]:
        raise HTTPException(status_code=409, detail="기존 외부 접근 규칙은 이 인스턴스에서 회수할 수 없습니다")
    try:
        rule = await run_sdk(manila.get_access_rule, conn, share_id, grant["i"])
    except Exception:
        raise HTTPException(status_code=502, detail="정확한 접근 규칙을 조회할 수 없습니다") from None
    if not rule:
        return
    # Exact rule 404 already proves cleanup; a deleted parent must not block it.
    # Existing rules still require current share management authority before denial.
    await storage_share(conn, share_id, token_info, run_sdk=run_sdk)
    if not storage_rule_matches(rule, grant, instance_id):
        raise HTTPException(status_code=409, detail="접근 규칙 소유권 또는 대상이 변경되었습니다")
    if rule.get("state") not in {"denying", "queued_to_deny"}:
        try:
            await run_sdk(manila.revoke_access_rule, conn, share_id, grant["i"])
        except Exception:
            raise HTTPException(status_code=502, detail="접근 규칙 회수 요청 실패") from None
    try:
        remaining = await run_sdk(manila.get_access_rule, conn, share_id, grant["i"])
    except Exception:
        raise HTTPException(status_code=502, detail="접근 규칙 회수 완료를 확인할 수 없습니다") from None
    if remaining is not None:
        raise HTTPException(
            status_code=409, detail="접근 규칙 회수가 아직 완료되지 않았습니다; 상태를 확인 후 다시 시도하세요"
        )


async def delete_instance(
    conn,
    instance_id: str,
    server,
    authority,
    *,
    project_id: str,
    delete_native=None,
    after_delete=None,
    run_sdk=None,
    logger=_logger,
) -> None:
    """Reclaim resources for an already-authorized server, in browser deletion order."""
    block_run_mutation = run_sdk
    run_sdk = run_sdk or asyncio.to_thread
    metadata = value(server, "metadata") or {}

    def warn(message, *args):
        if logger is not None:
            logger.warning(message, *args)

    from app.services.layer_consume_resources import cleanup, lookup_for_server

    block_ids = await lookup_for_server(
        instance_id, project_id, require_block=metadata.get("layer_transport") == "block"
    )

    if not block_ids:
        await revoke_instance_storage_grants(conn, instance_id, server, authority, run_sdk=run_sdk)
    for consume_id in block_ids:
        await cleanup(
            conn,
            consume_id,
            project_id=project_id,
            revoke_grants=lambda current: revoke_instance_storage_grants(
                conn, instance_id, current, authority, run_sdk=run_sdk
            ),
            run_mutation=block_run_mutation,
        )
    block_cleaned = bool(block_ids)

    if isinstance(server, InstanceInfo):
        strategy, file_storage_ids, upper_volume_id = (
            server.union_strategy,
            server.union_share_ids,
            server.union_upper_volume_id,
        )
    else:
        strategy, file_storage_ids, upper_volume_id = nova.union_cleanup_resources(metadata)
    health_id = metadata.get("union_health_id", "")

    # 헬스 토큰 폐기 (best-effort)
    if health_id:
        try:
            from app.services import instance_health as _ih_del

            await _ih_del.revoke_report_token_by_instance(health_id)
        except Exception:
            warn("헬스 토큰 폐기 실패 (instance=%s)", instance_id)

    # Nova 서버 삭제
    from app.services.palimpsest_catalog_cleanup import submit_instance_delete

    catalog_delete = await submit_instance_delete(conn, instance_id, server, authority)
    if not block_cleaned and not catalog_delete:
        await run_sdk(delete_native or nova.delete_server, conn, instance_id)
    from app.services.palimpsest_catalog_cleanup import finish_instance_delete

    await finish_instance_delete(conn, instance_id, server, authority)
    block_cleaned = block_cleaned or catalog_delete
    if after_delete is not None:
        await after_delete()

    # Strategy B: 전용 파일 스토리지 삭제
    if strategy == "dynamic" and not block_cleaned:
        for file_storage_id in file_storage_ids:
            if file_storage_id:
                try:
                    await run_sdk(manila.delete_file_storage, conn, file_storage_id)
                except Exception as ex:
                    warn(f"파일 스토리지 삭제 실패 {file_storage_id}: {ex}")

    # upper 볼륨 삭제
    if upper_volume_id and not block_cleaned:
        try:
            await run_sdk(cinder.delete_volume, conn, upper_volume_id)
        except Exception as ex:
            warn(f"Upper 볼륨 삭제 실패: {ex}")

    # Strategy A(prebuilt): CephX access rule 정리 (best-effort, svc_conn 사용)
    # NFS CIDR rule은 프로젝트 수준 grant이므로 VM 삭제 시 회수하지 않음 (관리자 수동 revoke).
    if strategy != "dynamic" and not block_cleaned:
        try:
            svc_conn_del = await run_sdk(keystone.get_service_project_connection)
            instance_name = value(server, "name")
            for file_storage_id in file_storage_ids:
                if not file_storage_id:
                    continue
                try:
                    access_rules = await run_sdk(manila.list_access_rules, svc_conn_del, file_storage_id)
                    for rule in access_rules:
                        if rule.get("access_type") == "cephx" and rule.get("access_to", "").startswith(
                            f"union-ro-{instance_name}-"
                        ):
                            await run_sdk(manila.revoke_access_rule, svc_conn_del, file_storage_id, rule["id"])
                except Exception as ex:
                    warn(f"prebuilt cephx rule 정리 실패 (share={file_storage_id}): {ex}")
        except Exception as ex:
            warn(f"prebuilt access rule 정리 중 svc_conn 획득 실패: {ex}")

    # Floating IP 정리 (해제 + 삭제)
    try:
        if not block_cleaned:
            await run_sdk(neutron.cleanup_instance_fips, conn, instance_id)
    except Exception as ex:
        warn(f"Floating IP 정리 실패: {ex}")
