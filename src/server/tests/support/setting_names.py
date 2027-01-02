"""What holds for the short name of every setting, whichever file it is in (docs/contract.md, "Settings")."""

from collections import Counter
from typing import Any

LONGEST_NAME = 30


def well_named(settings: list[dict[str, Any]]) -> None:
    """Every setting has a name that fits the row of a page, and no two under one `about` have the same."""
    for setting in settings:
        name = setting['name']
        assert isinstance(name, str), setting['key']
        assert 0 < len(name) <= LONGEST_NAME, (setting['key'], name)
        assert name == name.strip() and '.' not in name and '\n' not in name, (setting['key'], name)
    double = [
        named for named, times in Counter((each['about'], each['name']) for each in settings).items() if times > 1
    ]
    assert double == []
