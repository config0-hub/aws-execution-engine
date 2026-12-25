"""Event normalization and API Gateway responses for the Lambda entry points."""

import json
from typing import Any


class MethodNotAllowed(ValueError):
    """Raised when an API Gateway request uses a method other than POST."""


def is_apigw_event(event: dict[str, Any]) -> bool:
    """Tell whether the event came through API Gateway, format 1.0 or 2.0."""
    return "httpMethod" in event or ("requestContext" in event and "http" in event.get("requestContext", {}))


def normalize_event(event: dict[str, Any]) -> dict[str, Any]:
    """Extract the job payload from any supported invocation source."""
    # SNS: unwrap first record's Message
    if "Records" in event:
        records = event["Records"]
        if records and "Sns" in records[0]:
            message = records[0]["Sns"].get("Message", "{}")
            if isinstance(message, str):
                return json.loads(message)
            return message

    # API Gateway format 2.0: requestContext.http
    if "requestContext" in event and "http" in event.get("requestContext", {}):
        method = event["requestContext"]["http"].get("method", "")
        if method != "POST":
            raise MethodNotAllowed(f"Method {method} not allowed")
        body = event.get("body", "")
        if isinstance(body, str):
            return json.loads(body) if body else {}
        return body if isinstance(body, dict) else {}

    # API Gateway format 1.0: httpMethod
    if "httpMethod" in event:
        if event["httpMethod"] != "POST":
            raise MethodNotAllowed(f"Method {event['httpMethod']} not allowed")
        body = event.get("body", "")
        if isinstance(body, str):
            return json.loads(body) if body else {}
        return body if isinstance(body, dict) else {}

    # Direct invoke: event is the payload
    return event


def apigw_response(status_code: int, body: dict) -> dict:
    """Wrap result in API Gateway proxy response format."""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
