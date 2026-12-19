"""Operator-facing detail for a Nova server that failed while building."""

from types import SimpleNamespace

import pytest
from openstack.compute.v2.server import Server

from app.services import nova_failure

SERVER_ID = "1550785a-5b79-47e1-9f51-a62effd5db99"
FALLBACK = f"Server:{SERVER_ID} transitioned to failure state ERROR"
HAPROXY_502 = (
    "NeutronClientException: <html><body><h1>502 Bad Gateway</h1>\n"
    "The server returned an invalid or incomplete response.\n</body></html>\n"
)


class Recorder:
    """Async ``get_server`` double that returns queued servers and counts calls."""

    def __init__(self, *servers):
        self.servers = list(servers)
        self.calls = 0
        self.sleeps: list[float] = []

    async def fetch(self, server_id):
        assert server_id == SERVER_ID
        self.calls += 1
        item = self.servers[min(self.calls, len(self.servers)) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    async def sleep(self, seconds):
        self.sleeps.append(seconds)


def failed_server(fault):
    return Server(id=SERVER_ID, status="ERROR", fault=fault)


async def resolve(recorder):
    return await nova_failure.resolve_create_failure_detail(recorder.fetch, SERVER_ID, FALLBACK, sleep=recorder.sleep)


async def test_html_error_page_in_fault_becomes_one_plain_line():
    recorder = Recorder(failed_server({"message": HAPROXY_502, "code": 500}))

    detail = await resolve(recorder)

    assert detail == ("NeutronClientException: 502 Bad Gateway The server returned an invalid or incomplete response.")
    assert recorder.calls == 1


async def test_fault_recorded_just_after_the_error_state_is_still_found():
    recorder = Recorder(failed_server(None), failed_server(None), failed_server({"message": "No valid host"}))

    detail = await resolve(recorder)

    assert detail == "No valid host"
    assert recorder.calls == 3
    assert recorder.sleeps == [0.5, 1.0]


async def test_missing_fault_is_stated_with_the_server_id_instead_of_the_bare_sdk_text():
    recorder = Recorder(failed_server(None))

    detail = await resolve(recorder)

    assert detail.startswith(FALLBACK)
    assert "fault)을 기록하지 않았습니다" in detail
    assert SERVER_ID in detail.removeprefix(FALLBACK)
    assert recorder.calls == nova_failure.FAULT_ATTEMPTS


async def test_unreadable_server_keeps_the_original_text_without_retrying():
    recorder = Recorder(RuntimeError("404 server not found"))

    assert await resolve(recorder) == FALLBACK
    assert recorder.calls == 1
    assert recorder.sleeps == []


async def test_failure_before_a_server_exists_is_left_untouched():
    recorder = Recorder()

    detail = await nova_failure.resolve_create_failure_detail(recorder.fetch, None, "Volume create failed")

    assert detail == "Volume create failed"
    assert recorder.calls == 0


def test_attribute_style_fault_is_supported_and_long_messages_are_bounded():
    server = SimpleNamespace(fault=SimpleNamespace(message="x" * 1000))

    message = nova_failure.fault_message(server)

    assert len(message) == nova_failure.MAX_DETAIL_CHARS
    assert message.endswith("…")


@pytest.mark.parametrize("fault", [None, {}, {"code": 500}, {"message": "  \n "}])
def test_blank_faults_yield_no_message(fault):
    assert nova_failure.fault_message(failed_server(fault)) == ""
