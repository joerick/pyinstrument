from pyinstrument.util import truncate


def test_truncate_handles_short_max_length():
    assert truncate("abcdef", 2) == "ab"
    assert truncate("abcdef", 3) == "abc"
    assert truncate("abcdef", 0) == ""
    assert truncate("abcdef", -1) == ""
    assert truncate("abcdef", 5) == "ab..."
