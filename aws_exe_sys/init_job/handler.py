"""Lambda entrypoint for init_job — thin validation + dispatch layer.

Receives a SimplePayload, validates it, checks that the
referenced AWS resources exist, and dispatches to the appropriate
execution target (Lambda or CodeBuild).
"""

from dataclasses import fields
import logging
from typing import Any

from aws_exe_sys.common.lambda_handler import MethodNotAllowed, apigw_response, normalize_event
from aws_exe_sys.common.payload import PayloadValidationError, SimplePayload
from aws_exe_sys.init_job.dispatcher import dispatch
from aws_exe_sys.init_job.validate import validate_payload_resources

logger = logging.getLogger("init_job")

_PAYLOAD_FIELDS = frozenset(f.name for f in fields(SimplePayload))


def _invalid_field_names(exc: PayloadValidationError) -> list[str]:
    """Name the bad fields without the message text, which can repeat a caller's value.

    Each message starts with its field name, commands_b64 with an index
    ("commands_b64[0]") when one command is bad. A caller's value can itself
    contain "; ", so a token that is not a payload field name is dropped.
    """
    names = [message.split(" ", 1)[0].split("[", 1)[0] for message in str(exc).split("; ")]
    return [name for name in names if name in _PAYLOAD_FIELDS]


def handler(event: dict[str, Any], context: Any = None) -> dict:
    """Lambda entrypoint. Supports direct invoke, SNS, and API Gateway."""
    is_apigw = "httpMethod" in event or ("requestContext" in event and "http" in event.get("requestContext", {}))
    trigger_id = ""

    try:
        payload = SimplePayload.from_dict(normalize_event(event))
        trigger_id = payload.trigger_id
        payload.validate()

        resource_errors = validate_payload_resources(payload)
        if resource_errors:
            logger.error("init_job refused: trigger_id=%s errors=%s", trigger_id, resource_errors)
            result = {"status": "error", "errors": resource_errors}
            return apigw_response(400, result) if is_apigw else result

        dispatch(payload)

        result = {"status": "ok", "trigger_id": payload.trigger_id}
        return apigw_response(200, result) if is_apigw else result

    except MethodNotAllowed as exc:
        return apigw_response(405, {"status": "error", "error": str(exc)})
    except PayloadValidationError as exc:
        logger.error("init_job refused: trigger_id=%s invalid=%s", trigger_id, _invalid_field_names(exc))
        result = {"status": "error", "error": str(exc)}
        return apigw_response(400, result) if is_apigw else result
    except Exception as exc:
        logger.exception("init_job failed: trigger_id=%s", trigger_id)
        result = {"status": "error", "error": str(exc)}
        return apigw_response(500, result) if is_apigw else result
