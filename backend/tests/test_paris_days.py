"""The day of a moment in Paris, on both sides of summer time.

Paris is 2 hours ahead of UTC in summer and 1 hour in winter. At 22:30 UTC,
it is already the next day in summer and still the same day in winter. A
fixed offset gets one of the two cases wrong.
"""

from datetime import UTC, date, datetime

import pytest

from fanfaron.services.billing import paris_today
from fanfaron.services.event_mentions import EventMention
from fanfaron.team_time import PARIS, paris_day

DAY_IN_PARIS = {
    "event mention": lambda moment: EventMention("Gig", moment, all_day=False).day(
        PARIS
    ),
    "billing day": paris_today,
    "backoffice day": lambda moment: date.fromisoformat(paris_day(moment)),
}


@pytest.mark.parametrize("compute", DAY_IN_PARIS.values(), ids=DAY_IN_PARIS.keys())
@pytest.mark.parametrize(
    ("moment", "day"),
    [
        # Summer time began that morning: 00:30 on the 29th in Paris.
        (datetime(2027, 3, 28, 22, 30, tzinfo=UTC), date(2027, 3, 29)),
        # Winter time: 23:30 on the 1st in Paris.
        (datetime(2027, 12, 1, 22, 30, tzinfo=UTC), date(2027, 12, 1)),
    ],
    ids=["summer", "winter"],
)
def test_the_day_follows_summer_time(compute, moment, day):
    """The day in Paris uses the offset of that date."""
    assert compute(moment) == day
