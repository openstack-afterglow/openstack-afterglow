import pytest

from app.services import gpu_reservations as reservations


@pytest.mark.parametrize("status", reservations._HELD)
def test_others_see_a_booking_that_holds_its_time_as_reserved(status):
    assert reservations._public_status(status) == "reserved"


@pytest.mark.parametrize(
    ("status", "shown"), [("completed", "closed"), ("cancelled", "cancelled"), ("failed", "cancelled")]
)
def test_others_do_not_see_a_booking_that_never_ran_as_occupied_time(status, shown):
    """A cancelled booking was drawn over the next one, as if two bookings held the same GPU."""
    assert reservations._public_status(status) == shown
