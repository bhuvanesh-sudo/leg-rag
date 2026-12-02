import pytest

from legalrag.analysis.jsonutil import as_bool, as_int


@pytest.mark.parametrize(
    "value,expected",
    [
        (1, 1),
        ("1", 1),
        ("-2", -2),
        (" 3 ", 3),
        (True, None),
        ("x", None),
        (None, None),
        (1.5, None),
    ],
)
def test_as_int(value, expected):
    assert as_int(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (True, True),
        (False, False),
        ("true", True),
        ("False", False),
        ("yes", True),
        ("no", False),
        ("maybe", None),
        (1, None),
    ],
)
def test_as_bool(value, expected):
    assert as_bool(value) == expected
