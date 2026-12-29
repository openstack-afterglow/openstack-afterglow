import pytest

from app.services import gpu_reservations as reservations


@pytest.mark.parametrize("status", reservations._HELD)
def test_others_see_a_booking_that_holds_its_time_as_reserved(status):
    assert reservations._public_status(status) == "reserved"


@pytest.mark.parametrize(
    ("status", "shown"), [("completed", "closed"), ("cancelled", "cancelled"), ("failed", "failed")]
)
def test_others_do_not_see_a_booking_that_never_ran_as_occupied_time(status, shown):
    """The calendar draws "closed" and "cancelled" only; see test_gpu_booking_cancel for what is listed at all."""
    assert reservations._public_status(status) == shown
