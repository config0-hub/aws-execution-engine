"""Worker execution logic — download, decrypt, run commands, write result.

Single entrypoint: ``run()`` always writes an ExecutionResult to the
done_endpoint, even on failure. This is the key invariant.
"""

import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import zipfile

import boto3

from aws_exe_sys.common.callback import post_callback
from aws_exe_sys.common.payload import SimplePayload
from aws_exe_sys.common.result_writer import ExecutionResult, bounded_error, parse_s3_uri, write_result
from aws_exe_sys.common.sops import SopsKeyExpired, handle_sops
from aws_exe_sys.common.subprocess_runner import (
    ExecutionTimedOut,
    boto_config_until,
    run_commands,
    until_deadline,
)

logger = logging.getLogger(__name__)

_STEP_NAME_RE = re.compile(r"^step-(\d+)$")

_SCRATCH_ROOT_NAME = "aws-exe-sys-worker"
_WORKDIR_PREFIX = "run-"
_PACKAGE_CHUNK_BYTES = 1 << 20


def _scratch_root() -> Path:
    """Return the root reserved for worker-created per-run directories."""
    return Path(tempfile.gettempdir()) / _SCRATCH_ROOT_NAME


def cleanup_stale_workdirs(*, deadline: float) -> None:
    """Remove stale worker-owned run directories from the scratch root, no later than ``deadline``."""
    scratch_root = _scratch_root()
    scratch_root.mkdir(parents=True, exist_ok=True)

    for path in scratch_root.iterdir():
        if time.monotonic() >= deadline:
            raise ExecutionTimedOut("deadline passed while cleaning stale workspaces", [])
        if path.name.startswith(_WORKDIR_PREFIX) and not path.is_symlink() and path.is_dir():
            shutil.rmtree(path)


def fetch_code_s3(s3_location: str, *, deadline: float) -> str:
    """Download and extract a zip from S3 under the execution deadline.

    Returns the path to the extracted directory. The package is one GetObject
    whose body is read in the calling thread, chunk by chunk, on a client
    whose connect/read timeouts are the time left and whose retries are off
    (:func:`boto_config_until`): a stalled read raises at ``deadline`` as
    :class:`ExecutionTimedOut` (:func:`until_deadline`), and nothing is
    started that the process would wait for at exit. Extraction checks the
    deadline between members.
    """
    scratch_root = _scratch_root()
    scratch_root.mkdir(parents=True, exist_ok=True)
    work_dir = tempfile.mkdtemp(prefix=_WORKDIR_PREFIX, dir=scratch_root)
    bucket, key = parse_s3_uri(s3_location)

    local_zip = os.path.join(work_dir, "code.zip")
    s3_client = boto3.client("s3", config=boto_config_until(deadline))
    with until_deadline("fetching the package"), open(local_zip, "wb") as out:
        body = s3_client.get_object(Bucket=bucket, Key=key)["Body"]
        while chunk := body.read(_PACKAGE_CHUNK_BYTES):
            if time.monotonic() >= deadline:
                raise ExecutionTimedOut("deadline passed while fetching the package", [])
            out.write(chunk)

    with zipfile.ZipFile(local_zip, "r") as zf:
        for member in zf.infolist():
            if time.monotonic() >= deadline:
                raise ExecutionTimedOut("deadline passed while extracting the package", [])
            zf.extract(member, work_dir)
    os.unlink(local_zip)
    return work_dir


def _failed_step_diagnostic_fields(
    steps: list,
) -> tuple[str, str]:
    """Return failed_step ordinal and exit code when the engine recorded a failed step."""
    for step in steps:
        if step.status != "succeeded":
            match = _STEP_NAME_RE.match(step.step_name)
            failed_step = match.group(1) if match else "unknown"
            return failed_step, str(step.exit_code)
    return "unknown", "unknown"


def _codebuild_failure_diagnostic_fields(
    result: ExecutionResult,
) -> tuple[str, str, str]:
    """Classify a failed run using engine-owned facts only (no marker text)."""
    if result.error and result.error.startswith("execution timed out at "):
        failed_step, exit_code = _failed_step_diagnostic_fields(result.steps)
        return "execution_timed_out", failed_step, exit_code

    failed_step, exit_code = _failed_step_diagnostic_fields(result.steps)
    if failed_step != "unknown" or exit_code != "unknown":
        return "command_failed", failed_step, exit_code

    if result.error:
        if result.error.startswith("sops_key_expired"):
            classification = "sops_key_expired"
        elif result.error == "unknown error — result was never set":
            classification = "internal_error"
        else:
            classification = "worker_error"
        failed_step, _exit_code = _failed_step_diagnostic_fields(result.steps)
        return classification, failed_step, "unknown"

    return "unknown", "unknown", "unknown"


def _log_codebuild_failure_diagnostic(trigger_id: str, result: ExecutionResult) -> None:
    classification, failed_step, exit_code = _codebuild_failure_diagnostic_fields(result)
    logger.warning(
        "CodeBuild worker diagnostic: trigger_id=%s classification=%s failed_step=%s exit_code=%s",
        trigger_id,
        classification,
        failed_step,
        exit_code,
    )


def run(payload: SimplePayload) -> str:
    """Single worker entrypoint.

    Pipeline:
        1. Clean stale worker-owned scratch directories
        2. Download zip via fetch_code_s3
        3. handle_sops if sops_type provided
        4. Decode commands_b64
        5. run_commands with enriched env
        6. Build ExecutionResult
        7. ALWAYS write_result to done_endpoint (even on failure)
        8. If callback_url is set, best-effort POST the result (log-only on failure)

    ``timeout_seconds`` is the payload's T: one deadline for the whole run,
    counted from entry and enforced at every stage: every blocking preparation
    call (workspace cleanup, package download and extraction, the SSM key
    fetch and delete) ends at the deadline in the calling thread, ``sops
    --decrypt`` and the running command are killed with their process groups.
    The result is then ``failed`` with an error that names T.

    Returns the final status string ("succeeded" or "failed").
    """
    started_at = time.monotonic()
    deadline = started_at + payload.timeout_seconds
    result: ExecutionResult | None = None

    try:
        # 1. Remove workspaces left by earlier warm-container invocations.
        cleanup_stale_workdirs(deadline=deadline)

        # 2. Download and extract code package
        work_dir = fetch_code_s3(payload.s3_package_uri, deadline=deadline)

        # 3. Decrypt SOPS secrets if configured
        env_vars: dict[str, str] = {}
        if payload.sops_type is not None:
            env_vars = handle_sops(
                work_dir,
                sops_type=payload.sops_type,
                sops_path=payload.sops_path,
                deadline=deadline,
            )

        # 4. Decode commands
        commands = payload.decode_commands()

        # 5. Build subprocess environment (no os.environ mutation)
        proc_env = os.environ.copy()
        proc_env.update({k: str(v) for k, v in env_vars.items()})

        # If SOPS env replaced AWS_ACCESS_KEY_ID but did NOT supply
        # AWS_SESSION_TOKEN, clear the Lambda's own session token from proc_env.
        # Keeping the Lambda's token while using a different key+secret would
        # make the AWS provider fail with InvalidClientTokenId (mismatched triple).
        if "AWS_ACCESS_KEY_ID" in env_vars and "AWS_SESSION_TOKEN" not in env_vars:
            proc_env.pop("AWS_SESSION_TOKEN", None)

        # 6. Execute commands
        steps = run_commands(commands, env=proc_env, work_dir=work_dir, deadline=deadline)

        # 7. Determine overall status
        if steps and all(s.status == "succeeded" for s in steps):
            status = "succeeded"
        else:
            status = "failed"

        result = ExecutionResult(
            trigger_id=payload.trigger_id,
            status=status,
            steps=steps,
        )

    except ExecutionTimedOut as exc:
        logger.error(
            "Execution timed out at %ss: trigger_id=%s %s",
            payload.timeout_seconds,
            payload.trigger_id,
            exc,
        )
        classification = f"execution timed out at {payload.timeout_seconds} seconds"
        result = ExecutionResult(
            trigger_id=payload.trigger_id,
            status="failed",
            steps=exc.steps,
            error=bounded_error(f"{classification}: {exc}", classification=classification),
        )

    except SopsKeyExpired as exc:
        logger.error("SOPS key expired: trigger_id=%s %s", payload.trigger_id, exc)
        result = ExecutionResult(
            trigger_id=payload.trigger_id,
            status="failed",
            error=bounded_error(f"sops_key_expired: {exc}", classification="sops_key_expired"),
        )

    except Exception as exc:
        logger.exception("Worker run failed: trigger_id=%s", payload.trigger_id)
        result = ExecutionResult(
            trigger_id=payload.trigger_id,
            status="failed",
            error=bounded_error(str(exc) or type(exc).__name__, classification=type(exc).__name__),
        )

    finally:
        # Key invariant: ALWAYS write result to done_endpoint
        if result is None:
            result = ExecutionResult(
                trigger_id=payload.trigger_id,
                status="failed",
                error="unknown error — result was never set",
            )

        # Never log a command or its output: both can hold secrets. They are in the result.
        for step in result.steps:
            if step.status != "succeeded":
                logger.warning(
                    "Step finished: trigger_id=%s step=%s status=%s exit_code=%s duration=%.2fs",
                    payload.trigger_id,
                    step.step_name,
                    step.status,
                    step.exit_code,
                    step.duration_seconds,
                )

        elapsed = time.monotonic() - started_at
        if result.status == "failed":
            if payload.execution_target == "codebuild":
                _log_codebuild_failure_diagnostic(payload.trigger_id, result)
            logger.warning(
                "Worker finished: trigger_id=%s status=%s elapsed=%.2fs result=%s",
                payload.trigger_id,
                result.status,
                elapsed,
                payload.done_endpoint,
            )
        else:
            logger.info(
                "Worker finished: trigger_id=%s status=%s elapsed=%.2fs",
                payload.trigger_id,
                result.status,
                elapsed,
            )

        # A missing marker is indistinguishable from a running job to callers.
        # Do not report success when the terminal result could not be persisted.
        write_result(payload.done_endpoint, result)

        # Best-effort completion callback, only after the marker write above
        # has succeeded. No-op when callback_url is absent.
        post_callback(payload.callback_url, payload.callback_token, result)

    return result.status
