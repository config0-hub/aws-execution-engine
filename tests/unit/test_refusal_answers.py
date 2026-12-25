"""The full answers init_job gives to API Gateway requests it refuses."""

import json

import pytest

from aws_exe_sys.init_job.handler import handler


@pytest.mark.parametrize(
    "event",
    [
        pytest.param({"httpMethod": "GET", "body": "{}"}, id="format-1.0"),
        pytest.param({"requestContext": {"http": {"method": "GET"}}, "body": "{}"}, id="format-2.0"),
    ],
)
def test_apigw_get_405_full_body(event):
    assert handler(event) == {
        "statusCode": 405,
        "headers": {"Content-Type": "application/json"},
        "body": '{"status": "error", "error": "Method GET not allowed"}',
    }


@pytest.mark.parametrize(
    "event",
    [
        pytest.param({"httpMethod": "POST", "body": "[]"}, id="format-1.0"),
        pytest.param({"requestContext": {"http": {"method": "POST"}}, "body": "[]"}, id="format-2.0"),
    ],
)
def test_apigw_body_that_is_a_list_returns_500(event):
    response = handler(event)

    assert response["statusCode"] == 500
    body = json.loads(response["body"])
    assert set(body) == {"status", "error"}
    assert body["status"] == "error"
    assert "'list' object" in body["error"]
