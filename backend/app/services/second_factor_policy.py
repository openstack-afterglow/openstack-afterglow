"""Administrative writes to the next-login second-factor policy."""

from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.models.second_factor_policy import SecondFactorPolicy, SecondFactorPolicyUpdate
from app.services import activity, second_factor
from app.services import domain_auth as svc


def _enabled() -> bool:
    return svc.get_settings().totp_enabled is True


async def read_policy() -> dict:
    async with second_factor._storage() as session:
        scope, revision = await second_factor.policy_state(session)
    return {"scope": scope, "revision": revision, "enabled": _enabled()}


def _conflict() -> svc.DomainAuthConflict:
    return svc.DomainAuthConflict("The second-factor policy has changed", code="second_factor_policy_revision_conflict")


async def update_policy(req: SecondFactorPolicyUpdate, *, actor: dict) -> dict:
    if not _enabled():
        raise svc.DomainAuthDenied("The second factor is switched off", code="second_factor_disabled")
    actor_id = actor["user_id"]
    async with second_factor._storage() as session:
        scope, revision = await second_factor.policy_state(session)
        if revision != req.revision:
            raise _conflict()
        # Serialize the lockout check with removal of this administrator’s active factor.
        if (
            second_factor.SCOPE_RANK[req.scope] > second_factor.SCOPE_RANK[scope]
            and await second_factor._load(session, actor_id, "active", for_update=True) is None
        ):
            raise svc.DomainAuthConflict(
                "Set up your own second factor before increasing enforcement",
                code="second_factor_policy_enrolment_required",
            )
        values = {
            "scope": req.scope,
            "revision": revision + 1,
            "updated_by_user_id": actor_id,
            "updated_at": datetime.now(UTC),
        }
        if revision == 0:
            session.add(SecondFactorPolicy(id=1, **values))
            try:
                await session.flush()
            except IntegrityError:
                raise _conflict() from None
        else:
            result = await session.execute(
                update(SecondFactorPolicy)
                .where(SecondFactorPolicy.id == 1, SecondFactorPolicy.revision == revision)
                .values(**values)
            )
            if result.rowcount != 1:
                raise _conflict()
    await activity.record(
        project_id=actor.get("project_id", ""),
        user_id=actor_id,
        username=actor.get("username", ""),
        resource_type="second_factor_policy",
        action="second_factor_policy.update",
        status="success",
        resource_id="global",
        extra={"previous_scope": scope, "scope": req.scope, "revision": revision + 1},
    )
    return {"scope": req.scope, "revision": revision + 1, "enabled": True}
