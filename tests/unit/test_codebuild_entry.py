"""The CodeBuild entry: ``python3 -m aws_exe_sys.worker.handler`` with the payload in env vars.

Each test starts the real module in a subprocess, against the stand-in S3
server of ``test_worker_run.py``, and reads the exit code and the result marker.
"""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from tests.unit import test_worker_run as worker_run_tests

stalled_aws = worker_run_tests.stalled_aws


def _run_codebuild_entry(**overrides: str) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "TRIGGER_ID": "t-codebuild",
        "S3_PACKAGE_URI": "s3://pkg-bucket/exec/package.zip",
        "COMMANDS_B64": worker_run_tests._encode_commands(["echo ok"]),
        "DONE_ENDPOINT": worker_run_tests.DONE_ENDPOINT,
        "EXECUTION_TARGET": "codebuild",
        "TIMEOUT_SECONDS": "60",
        **overrides,
    }
    return subprocess.run(
        [sys.executable, "-m", "aws_exe_sys.worker.handler"],
        cwd=Path(__file__).resolve().parents[2],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )


def _only_marker(stalled_aws) -> dict:
    """Return the one marker written, without the step durations, and forget it."""
    assert len(stalled_aws.markers) == 1
    _written_at, marker = stalled_aws.markers.pop()
    for step in marker["steps"]:
        del step["duration_seconds"]
    return marker


def test_empty_trigger_id_exits_non_zero_and_writes_failed_marker(stalled_aws):
    proc = _run_codebuild_entry(TRIGGER_ID="")

    assert proc.returncode != 0
    assert "trigger_id must be non-empty" in proc.stderr
    assert _only_marker(stalled_aws) == {
        "trigger_id": "",
        "status": "failed",
        "steps": [],
        "error": "pre-run failure: trigger_id must be non-empty",
    }


def test_invalid_codebuild_payload_writes_pre_run_failure_marker(stalled_aws):
    proc = _run_codebuild_entry(TIMEOUT_SECONDS="")

    assert proc.returncode != 0
    assert "timeout_seconds must be a positive integer, got 0" in proc.stderr
    assert _only_marker(stalled_aws) == {
        "trigger_id": "t-codebuild",
        "status": "failed",
        "steps": [],
        "error": "pre-run failure: timeout_seconds must be a positive integer, got 0",
    }


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("SOPS_TYPE", "none", "sops_type must be one of ['kms', 'ssm'] or None, got 'none'"),
        ("SOPS_TYPE", "null", "sops_type must be one of ['kms', 'ssm'] or None, got 'null'"),
        ("SOPS_TYPE", " ", "sops_type must be one of ['kms', 'ssm'] or None, got ' '"),
        ("CALLBACK_TOKEN", "none", "callback_url is required when callback_token is set"),
    ],
)
def test_only_an_empty_variable_means_absent(stalled_aws, name, value, reason):
    proc = _run_codebuild_entry(**{name: value})

    assert proc.returncode != 0
    assert _only_marker(stalled_aws)["error"] == f"pre-run failure: {reason}"

    empty = _run_codebuild_entry(**{name: ""})
    assert empty.returncode == 0, empty.stderr
    assert _only_marker(stalled_aws)["status"] == "succeeded"


@pytest.mark.parametrize("done_endpoint", ["", "not-an-s3-uri"])
def test_invalid_codebuild_payload_without_usable_done_endpoint_writes_no_marker(stalled_aws, done_endpoint):
    """There is nowhere to write to: the reason is in the log only, and the build still fails."""
    proc = _run_codebuild_entry(DONE_ENDPOINT=done_endpoint)

    assert proc.returncode != 0
    assert f"done_endpoint is not a valid S3 URI: {done_endpoint!r}" in proc.stderr
    assert stalled_aws.markers == []


def test_dispatch_only_fields_do_not_change_the_outcome(stalled_aws):
    """The state machine always sends COMPUTE_TYPE, and its default is the CodeBuild
    project's own value, which can be a name that ``SimplePayload`` refuses."""
    without = _run_codebuild_entry()
    assert without.returncode == 0, without.stderr
    marker_without = _only_marker(stalled_aws)
    assert marker_without["status"] == "succeeded"

    with_fields = _run_codebuild_entry(COMPUTE_TYPE="BUILD_LAMBDA_1GB", EXECUTION_MODE="direct")
    assert with_fields.returncode == 0, with_fields.stderr
    assert _only_marker(stalled_aws) == marker_without
