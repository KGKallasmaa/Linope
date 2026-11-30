"""A ready line may carry schemas and a note. The kernel copies them through."""

from __future__ import annotations

import subprocess
import sys

from kernel.command.events import CollectingEventSink
from kernel.command.process.clerk import KernelRuntime, _started_row
from kernel.process.process_creat.activation import ProcessActivation
from kernel.process.process_creat.instances import CapabilityDefinition
from kernel.process.process_manager.capability_process import CapabilityProcess
from kernel.process.process_runtime.runtime import _ready_line


def test_a_ready_line_keeps_schemas_and_a_note() -> None:
    line = _ready_line(7, _Adapter({"schemas": [{"name": "other"}], "note": " later "}))

    assert line == {
        "event": "ready",
        "pid": 7,
        "schemas": [{"name": "other"}],
        "note": "later",
    }


def test_a_ready_line_without_a_description_stays_as_it_was() -> None:
    assert _ready_line(7, None) == {"event": "ready", "pid": 7}
    assert _ready_line(7, _Broken()) == {"event": "ready", "pid": 7}


def test_open_program_remembers_what_ready_reported() -> None:
    stub = """
import json, sys
sys.stdin.readline()
sys.stdout.write(json.dumps({
    "event": "ready",
    "schemas": [{"name": "other"}],
    "note": "later",
}) + "\\n")
sys.stdout.flush()
"""
    child = subprocess.Popen(
        [sys.executable, "-c", stub],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )
    process = CapabilityProcess(
        ProcessActivation(
            definition=CapabilityDefinition(instance_id="tools.other"),
            pid=int(child.pid or 0),
        ),
        child=child,
    )
    try:
        process.open_program(timeout=2)
        assert process.schemas == [{"name": "other"}]
        assert process.note == "later"
        assert _started_row("tools.other", process) == {
            "pid": process.pid,
            "capability": "tools.other",
            "schemas": [{"name": "other"}],
            "note": "later",
        }
    finally:
        process.stop()


def test_a_start_row_without_a_report_names_only_the_process() -> None:
    process = CapabilityProcess(
        ProcessActivation(
            definition=CapabilityDefinition(instance_id="tools.read"),
            pid=8,
        )
    )

    assert _started_row("tools.read", process) == {"pid": 8, "capability": "tools.read"}


def test_stop_closes_one_process_and_says_so() -> None:
    sink = CollectingEventSink()
    runtime = KernelRuntime(sink)
    process = _Stoppable(12)
    runtime._items.append(("tools.other", process))

    assert runtime.stop_process("12") == {"stopped": 12}
    assert process.stopped
    assert runtime.processes() == ()
    assert [event.kind for event in sink.events] == ["process.closed"]
    assert sink.events[0].data == {"capability": "tools.other"}
    assert sink.events[0].pid == 12


class _Adapter:
    def __init__(self, found: dict) -> None:
        self._found = found

    def describe(self) -> dict:
        return self._found


class _Broken:
    def describe(self) -> dict:
        raise RuntimeError("describe failed")


class _Stoppable:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True
