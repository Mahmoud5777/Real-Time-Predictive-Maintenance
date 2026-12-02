import argparse

import pytest

from scripts.mark_stale_tasks import positive_minutes


@pytest.mark.parametrize("value", ["0", "-1"])
def test_older_than_minutes_must_be_positive(value):
    with pytest.raises(argparse.ArgumentTypeError):
        positive_minutes(value)


def test_older_than_minutes_accepts_positive_value():
    assert positive_minutes("60") == 60
