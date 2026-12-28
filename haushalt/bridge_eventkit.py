"""The real bridge: the Swift helper, run once per call. Only this module starts it."""

import json
import subprocess
from pathlib import Path
from typing import Any

# Long enough for the person to answer the question macOS asks on first access.
TIMEOUT_SECONDS = 120


class EventKitBridge:
    def __init__(self, helper: Path, timeout: float = TIMEOUT_SECONDS) -> None:
        self.helper = helper
        self.timeout = timeout

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        try:
            done = subprocess.run(
                [str(self.helper)],
                input=json.dumps(request).encode("utf-8"),
                capture_output=True,
                timeout=self.timeout,
                check=True,
            )
            answer = json.loads(done.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            return {"ok": False, "error": "failed", "message": str(error)}
        if not isinstance(answer, dict):
            return {"ok": False, "error": "failed", "message": "unreadable answer"}
        return answer
