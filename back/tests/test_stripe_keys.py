"""#422: Stripe idempotency keys don't collide across databases on one account."""

from datetime import datetime, timezone

from app.core.stripe_client import row_key


def test_a_row_keeps_its_key_as_read_back_from_the_database():
    made = datetime(2026, 12, 10, 17, 4, 5, 123456, tzinfo=timezone.utc)
    # MariaDB gives it back naive, in UTC, without the microseconds.
    read_back = datetime(2026, 12, 10, 17, 4, 5)
    assert row_key("checkout", 3, made) == row_key("checkout", 3, read_back)
    assert row_key("refund", 3, made, 0, 500) == "refund-3-1796922245-0-500"


def test_the_same_id_in_another_database_gets_another_key():
    first = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    after_a_reset = datetime(2026, 12, 10, 15, 30, tzinfo=timezone.utc)
    assert row_key("checkout", 3, first) != row_key("checkout", 3, after_a_reset)
