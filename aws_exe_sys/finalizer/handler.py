"""Create a failed fallback result when CodeBuild did not write one."""

from __future__ import annotations

import json
import logging
from typing import Any

from aws_exe_sys.common.result_writer import ExecutionResult, write_result_if_absent

logger = logging.getLogger(__name__)

_SUCCEEDED = "codebuild_succeeded_without_result"
_FAILED = "codebuild_failed_without_result"
_TIMED_OUT = "codebuild_timed_out_without_result"
_STOPPED = "codebuild_stopped_without_result"
_TERMINAL_RESULT_MISSING = "codebuild_terminal_result_missing"


def _require_non_empty_string(event: dict[str, Any], field: str) -> str:
    if field not in event:
        raise ValueError(f"{field} is required")

    value = event[field]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _require_terminal_context(event: dict[str, Any]) -> dict[str, Any]:
    if "terminal_context" not in event:
        raise ValueError("terminal_context is required")

    terminal_context = event["terminal_context"]
    if not isinstance(terminal_context, dict):
        raise ValueError("terminal_context must be an object")
    return terminal_context


def _terminal_text(terminal_context: dict[str, Any]) -> str:
    """Return the text to classify: the error name plus the build's own status.

    A real Cause is the whole CodeBuild record, whose field and variable names
    contain TIMEOUT for every build, so only its BuildStatus is searched.
    """
    if "outcome" in terminal_context:
        return json.dumps(terminal_context, sort_keys=True, separators=(",", ":")).upper()

    cause = terminal_context["Cause"]
    try:
        status = json.loads(cause)["Build"]["BuildStatus"]
    except (ValueError, KeyError, TypeError):
        # Not a build record, such as a StartBuild refusal: search the text as it is.
        status = cause
    return f"{terminal_context['Error']} {status}".upper()


def _classify_terminal_context(terminal_context: dict[str, Any]) -> str:
    if "outcome" in terminal_context:
        outcome = terminal_context["outcome"]
        if outcome == "succeeded":
            return _SUCCEEDED
        elif outcome != "failed":
            raise ValueError(f"unknown terminal outcome: {outcome!r}")
    elif "Error" in terminal_context and "Cause" in terminal_context:
        pass
    else:
        return _TERMINAL_RESULT_MISSING

    # The error name of a failed build is States.TaskFailed, so FAILED is checked last.
    text = _terminal_text(terminal_context)
    if any(token in text for token in ("TIMED_OUT", "TIMED OUT", "TIMEOUT", "STATES.TIMEOUT")):
        return _TIMED_OUT
    elif any(token in text for token in ("STOPPED", "ABORTED", "CANCELLED", "CANCELED")):
        return _STOPPED
    elif any(token in text for token in ("FAILED", "FAULT")):
        return _FAILED
    else:
        return _TERMINAL_RESULT_MISSING


def _fallback_error(classification: str, terminal_context: dict[str, Any]) -> str:
    context_json = json.dumps(terminal_context, sort_keys=True, separators=(",", ":"))
    return f"{classification}: terminal_context={context_json}"


def handler(event: dict[str, Any], context: Any = None) -> dict[str, str]:
    """Atomically create a failed result, or preserve the worker's existing result."""
    del context

    trigger_id = _require_non_empty_string(event, "trigger_id")
    done_endpoint = _require_non_empty_string(event, "done_endpoint")
    terminal_context = _require_terminal_context(event)
    classification = _classify_terminal_context(terminal_context)

    result = ExecutionResult(
        trigger_id=trigger_id,
        status="failed",
        steps=[],
        error=_fallback_error(classification, terminal_context),
    )

    # Never log terminal_context: it holds the build's environment.
    if write_result_if_absent(done_endpoint, result):
        logger.error(
            "Fallback result written: trigger_id=%s classification=%s result=%s",
            trigger_id,
            classification,
            done_endpoint,
        )
        return {"status": "created", "trigger_id": trigger_id}
    logger.info("Worker result preserved: trigger_id=%s", trigger_id)
    return {"status": "preserved", "trigger_id": trigger_id}
