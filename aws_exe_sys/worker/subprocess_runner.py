"""Run the shell commands in order under the execution deadline."""

from __future__ import annotations

import subprocess
import time

from aws_exe_sys.common.result_writer import StepResult
from aws_exe_sys.worker.deadline import ExecutionTimedOut, run_until_deadline


def run_commands(
    commands: list[str],
    env: dict[str, str] | None = None,
    work_dir: str | None = None,
    *,
    deadline: float,
) -> list[StepResult]:
    """Execute *commands* sequentially, stopping on first non-zero exit.

    Each command is run via ``subprocess.Popen`` with ``shell=True`` and
    ``stderr=subprocess.STDOUT`` so that stderr is merged into stdout. Every
    command starts its own session (process group) so a deadline kill reaches
    the shell AND its children.

    Args:
        commands: Shell command strings to execute in order.
        env:      Environment dict passed to each subprocess.  ``None``
                  inherits the current process environment.
        work_dir: Working directory for subprocesses.  ``None`` inherits
                  the current working directory.
        deadline: ``time.monotonic()`` value by which the WHOLE run must be
                  done. It is one deadline for the sequence, not a fresh
                  allowance per command.

    Returns:
        A list of :class:`StepResult` — one per command attempted.
        If a command fails (non-zero exit), execution stops and
        remaining commands are not attempted.

    Raises:
        ExecutionTimedOut: the deadline passed before a command could start,
            or while one was running. The running command's process group is
            killed first; the exception carries the steps so far, the killed
            one recorded as ``failed``.
    """
    results: list[StepResult] = []

    for idx, cmd in enumerate(commands):
        step_name = f"step-{idx}"
        if time.monotonic() >= deadline:
            raise ExecutionTimedOut(f"deadline passed before {step_name} started", results)

        start = time.monotonic()
        exit_code, stdout_bytes, _, timed_out = run_until_deadline(
            cmd,
            deadline=deadline,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=work_dir,
            env=env,
        )
        elapsed = time.monotonic() - start

        output = stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else ""
        status = "succeeded" if exit_code == 0 and not timed_out else "failed"

        results.append(
            StepResult(
                step_name=step_name,
                status=status,
                exit_code=exit_code,
                duration_seconds=round(elapsed, 4),
                output=output,
            )
        )

        if timed_out:
            raise ExecutionTimedOut(f"deadline passed while {step_name} was running; killed", results)

        if exit_code != 0:
            break

    return results
