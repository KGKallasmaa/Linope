"""Fail when an agent loop imports or names another capability.

Run: python ci/capability_ci/check_loop_boundary.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LOOPS = ROOT / "capability" / "agent_loop"

# A listed line is allowed. The needle must appear on that line, and the reason says why.
EXCEPTIONS = (
    (
        "capability/agent_loop/linope/reply.py",
        "capability.model.model_runtime.blocks",
        "the shared format of a model run result",
    ),
    (
        "capability/agent_loop/linope/loop.py",
        "capability.prompt.prompt_load.prompt_load",
        "the system prompt",
    ),
    (
        "capability/agent_loop/pi/main.mjs",
        "model.openai_chat_model",
        "the default model card",
    ),
)

_IMPORT = re.compile(r"(?:^|\s)(?:from|import)\s+capability\.([A-Za-z0-9_]+)")
_NAME = re.compile(r"""["']((?:tools|model|sandbox|context|prompt)\.[A-Za-z0-9_.]+)["']""")


def sources() -> list[Path]:
    if not LOOPS.is_dir():
        return []
    found: list[Path] = []
    for path in LOOPS.rglob("*"):
        if path.suffix not in {".py", ".mjs"}:
            continue
        if "tests" in path.parts or "node_modules" in path.parts:
            continue
        found.append(path)
    return found


def main() -> int:
    failures: list[str] = []
    used = [False] * len(EXCEPTIONS)
    for path in sources():
        relative = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), start=1):
            if _allowed(relative, line, used):
                continue
            imported = _IMPORT.search(line)
            if imported is not None and imported.group(1) != "agent_loop":
                failures.append(f"{relative}:{number}: a loop imports another capability: {line.strip()}")
            named = _NAME.search(line)
            if named is not None:
                failures.append(
                    f"{relative}:{number}: a loop names {named.group(1)}: {line.strip()}"
                )
    for index, (path, needle, reason) in enumerate(EXCEPTIONS):
        if not used[index]:
            failures.append(f"{path}: exception for {reason} does not match: {needle}")
    if failures:
        print("\n".join(failures))
        print(f"{len(failures)} loop boundary violation(s)")
        return 1
    print("loop boundary check passed")
    return 0


def _allowed(relative: str, line: str, used: list[bool]) -> bool:
    for index, (path, needle, _reason) in enumerate(EXCEPTIONS):
        if relative == path and needle in line:
            used[index] = True
            return True
    return False


if __name__ == "__main__":
    sys.exit(main())
