"""The one execution deadline that every blocking call of a run shares."""

from __future__ import annotations

from collections.abc import Iterator
import contextlib
import os
import signal
import subprocess
import time

from botocore.config import Config
from botocore.exceptions import ConnectTimeoutError, ReadTimeoutError

from aws_exe_sys.common.result_writer import StepResult


class ExecutionTimedOut(Exception):
    """The execution deadline passed while commands were still running.

    ``steps`` holds every step attempted up to and including the one that
    was killed, so the caller can still report partial progress.
    """

    def __init__(self, message: str, steps: list[StepResult]):
        super().__init__(message)
        self.steps = steps


def boto_config_until(deadline: float) -> Config:
    """A botocore ``Config`` whose connect and read timeouts are the time left to ``deadline``.

    Retries are off (one attempt), so a stalled AWS call (headers sent, body
    withheld) surfaces once as a ``ReadTimeoutError`` or ``ConnectTimeoutError``
    at the deadline, in the calling thread, instead of being retried against
    the same timeout after T; :func:`until_deadline` maps it to ExecutionTimedOut.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ExecutionTimedOut("deadline passed", [])
    return Config(connect_timeout=remaining, read_timeout=remaining, retries={"total_max_attempts": 1})


@contextlib.contextmanager
def until_deadline(what: str) -> Iterator[None]:
    """Make a botocore connect/read timeout inside the block the execution deadline.

    Every AWS call under the execution deadline runs inside this block, on a
    client built with :func:`boto_config_until`: the package GetObject and its
    body read, the SSM key GetParameter and DeleteParameter. The call runs in
    the calling thread, nothing is started that could outlive it, and a
    timeout raises ExecutionTimedOut so the result marker is written at T
    exactly as for a killed command. Every other error propagates unchanged.
    """
    try:
        yield
    except (ReadTimeoutError, ConnectTimeoutError) as exc:
        raise ExecutionTimedOut(f"deadline passed while {what}: {exc}", []) from exc


def run_until_deadline(
    args,
    *,
    deadline: float,
    **popen_kwargs,
) -> tuple[int, bytes | str, bytes | str | None, bool]:
    """Start ``args`` in its own session and wait for it, no later than ``deadline``.

    Every subprocess the engine runs under the execution deadline goes through
    here: the shell commands in :func:`run_commands` and ``sops --decrypt``.
    ``start_new_session=True`` puts the process in its own process group so the
    deadline kill (SIGKILL on the group) reaches the process AND its children.

    Returns ``(returncode, stdout, stderr, timed_out)``. ``stdout``/``stderr``
    are whatever ``popen_kwargs`` asked ``Popen`` to capture.
    """
    proc = subprocess.Popen(args, start_new_session=True, **popen_kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=max(deadline - time.monotonic(), 0))
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        stdout, stderr = proc.communicate()
        return proc.returncode, stdout, stderr, True
    return proc.returncode, stdout, stderr, False
