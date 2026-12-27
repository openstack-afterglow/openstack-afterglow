"""The setup command of a server: made and followed by a domain manager, fetched and answered by the server itself."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.deps import require_domain_manager
from app.rate_limit import _get_real_ip
from app.services import gpu_server_script as scripts
from app.services import gpu_server_setup as setup

router = APIRouter(prefix="/gpu-reservations/server-setups")
# Without a login: the random code in the path is what is checked. Request logs only have the template of the route.
public_router = APIRouter()

FETCHES_PER_MINUTE = 60
# A script asks every two seconds, and several servers may share one address.
STATUS_PER_MINUTE = 600
_HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
}


@router.post("", status_code=201)
async def create(body: setup.SetupRequest, principal: dict = Depends(require_domain_manager)):
    """The command for one server, valid for 30 minutes. It is shown only in this answer."""
    return await setup.create(principal, body)


@router.get("/{setup_id}")
async def read(setup_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await setup.view(principal, str(setup_id))


@router.delete("/{setup_id}")
async def cancel(setup_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await setup.cancel(principal, str(setup_id))


def _text(content: str, status: int = 200) -> Response:
    return Response(content, status, media_type="text/plain; charset=utf-8", headers=_HEADERS)


def _refused() -> Response:
    """The same for a code that never existed, was used, was cancelled or has expired."""
    return _text(
        scripts.refusal(
            "이 명령은 없거나, 만료되었거나, 이미 사용되었습니다. 마법사에서 새 명령을 만드세요.",
            "This command does not exist, has expired or was used already. Make a new one in the wizard.",
        ),
        404,
    )


async def _answer(request: Request, action: str, limit: int, work) -> Response:
    """Whatever happens, the body can be piped into a shell."""
    try:
        if not await scripts.allow(_get_real_ip(request), action, limit):
            return _text(
                scripts.refusal(
                    "요청이 너무 많습니다. 잠시 뒤 다시 실행하세요.", "Too many requests. Try again in a moment."
                ),
                429,
            )
        return await work() or _refused()
    except HTTPException as exc:
        if exc.status_code == 400:
            return _text(scripts.refusal("보고 내용이 올바르지 않습니다.", "The report is not valid."), 400)
        return _text(
            scripts.refusal(
                "지금은 처리할 수 없습니다. 잠시 뒤 다시 실행하세요.", "Not available now. Try again in a moment."
            ),
            503,
        )


@public_router.get("/{code}")
async def fetch(code: str, request: Request):
    """The script of this code as plain text. It holds an account name and a public key, no secret."""

    async def work():
        text = await setup.script(code)
        return _text(text) if text is not None else None

    return await _answer(request, "fetch", FETCHES_PER_MINUTE, work)


@public_router.post("/{code}/report")
async def report(code: str, request: Request):
    """The SSH ports and public host keys of the server that ran the script."""

    async def work():
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > setup.MAX_REPORT:
                raise setup.error("report_invalid", 400)
        return _text("accepted\n", 202) if await setup.report(code, body) else None

    return await _answer(request, "report", FETCHES_PER_MINUTE, work)


@public_router.get("/{code}/status")
async def status(code: str, request: Request):
    async def work():
        text = await setup.status_text(code)
        return _text(text) if text is not None else None

    return await _answer(request, "status", STATUS_PER_MINUTE, work)


@public_router.get("/{rest:path}", include_in_schema=False)
async def malformed(rest: str):
    return _refused()
