"""Lambda + CodeBuild entrypoint for the simplified worker."""

from dataclasses import asdict, fields
import logging
import os
from typing import Any

from aws_exe_sys.common.lambda_handler import normalize_event
from aws_exe_sys.common.payload import PayloadValidationError, SimplePayload
from aws_exe_sys.common.result_writer import ExecutionResult, bounded_error, write_result
from aws_exe_sys.worker.run import run

logger = logging.getLogger(__name__)

# Dispatch-only fields (CONTRACT.md v5.1, v5.2): no in-container code reads them.
_DISPATCH_ONLY_FIELDS = frozenset({"execution_mode", "compute_type"})


def _write_prerun_failure(payload_dict: dict[str, Any], error_msg: str) -> None:
    """Write a ``failed`` ExecutionResult for a failure that happened BEFORE run().

    ``run()`` owns the always-write-a-result invariant once it is entered, but a
    parse/validate failure never reaches it — and the WATCH side treats an absent
    done-marker as "still running", so a skipped write parks the order forever.
    This closes that hole: it writes the same canonical ExecutionResult to the
    raw payload's ``done_endpoint`` so finalize can still see a terminal result.
    """
    done_endpoint = payload_dict.get("done_endpoint", "")
    if not done_endpoint:
        raise ValueError("worker pre-run failure has no done_endpoint; terminal result cannot be written")

    result = ExecutionResult(
        trigger_id=payload_dict.get("trigger_id", ""),
        status="failed",
        error=bounded_error(error_msg, classification="pre-run failure"),
    )
    write_result(done_endpoint, result)


def handler(event: dict[str, Any], context: Any = None) -> dict:
    """Lambda handler — extract the payload and call run().

    Parse, validate, and run are wrapped so a pre-run failure STILL writes a
    ``failed`` ExecutionResult to ``done_endpoint`` via the handler-level
    ``finally`` (the always-write-a-result invariant). ``run()`` writes its own
    result once entered, so the finally only writes when run() was never reached.
    """
    payload_dict: dict[str, Any] = {}
    reached_run = False
    error_msg = ""

    try:
        payload_dict = normalize_event(event)
        payload = SimplePayload.from_dict(payload_dict)
        payload.validate()
        reached_run = True
        status = run(payload)
        return {"status": status}
    except (PayloadValidationError, ValueError, KeyError, TypeError) as exc:
        error_msg = f"pre-run failure: {exc}"
        logger.exception("worker pre-run failure: trigger_id=%s", payload_dict.get("trigger_id"))
        return {"status": "failed", "error": error_msg}
    finally:
        if not reached_run:
            _write_prerun_failure(payload_dict, error_msg or "pre-run failure: unknown error")


def _payload_from_env() -> SimplePayload:
    """Build the payload of a CodeBuild run from its environment variables.

    Only an empty value means absent here. from_dict() would also drop the
    texts "null" and "none" and blank text, which validate() must refuse.
    """
    values: dict[str, Any] = {
        f.name: os.environ.get(f.name.upper(), "")
        for f in fields(SimplePayload)
        if f.name not in _DISPATCH_ONLY_FIELDS
    }
    for name in ("sops_type", "sops_path", "callback_url", "callback_token"):
        values[name] = values[name] or None
    values["timeout_seconds"] = SimplePayload._coerce_int(values["timeout_seconds"])
    return SimplePayload(**values)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    payload = _payload_from_env()
    try:
        payload.validate()
    except PayloadValidationError as exc:
        # Store the reason, as handler() does for Lambda, and still fail the
        # build. Without a usable done_endpoint this raises and writes nothing.
        _write_prerun_failure(asdict(payload), f"pre-run failure: {exc}")
        raise
    status = run(payload)
    exit(0 if status == "succeeded" else 1)
