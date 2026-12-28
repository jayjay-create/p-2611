"""The seam `helper/reminders.swift`, against real Apple Reminders.

Runs only on a Mac and only when asked for:

    HAUSHALT_MAC_HELPER_TEST=1 uv run pytest tests/test_helper_mac.py

macOS then asks for access to Reminders. The test works on two lists of its own and
never looks into any other. The helper cannot remove a list, so delete the two
"Haushalt-Test" lists by hand afterwards.
"""

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from haushalt import install
from haushalt.bridge_eventkit import EventKitBridge

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("HAUSHALT_MAC_HELPER_TEST") != "1",
    reason="needs a Mac, real Reminders and HAUSHALT_MAC_HELPER_TEST=1",
)

MINE = "haushalt-tool://r/r_test_mine"
WRONG = "haushalt-tool://r/r_test_other"


def test_the_helper_refuses_an_item_of_another_list_or_marker(tmp_path: Path) -> None:
    helper = tmp_path / "reminders-helper"
    install.build_helper(helper, install.run)
    bridge = EventKitBridge(helper)

    def call(**request: Any) -> dict[str, Any]:
        return bridge.call(request)

    first = call(op="ensure_list", id=None, title="Haushalt-Test 1 (bitte löschen)")
    assert first["ok"], first
    second = call(op="ensure_list", id=None, title="Haushalt-Test 2 (bitte löschen)")
    ours, other = first["id"], second["id"]
    fields = {"title": "Probe", "notes": MINE, "url": MINE, "due": "2099-01-01T09:00"}
    item = call(op="save", list=ours, item=None, marker=MINE, fields=fields)["id"]
    try:
        before = call(op="fetch", list=ours)["items"]
        for list_id, marker in ((ours, WRONG), (other, MINE)):
            changed = call(
                op="save", list=list_id, item=item, marker=marker, fields={"title": "Nein"}
            )
            assert changed["error"] == "refused", changed
            removed = call(op="remove", list=list_id, item=item, marker=marker)
            assert removed["error"] == "refused", removed
        assert call(op="fetch", list=ours)["items"] == before
    finally:
        assert call(op="remove", list=ours, item=item, marker=MINE)["ok"]
