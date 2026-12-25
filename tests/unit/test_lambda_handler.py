"""Unit tests for aws_exe_sys/common/lambda_handler.py."""

import json

import pytest

from aws_exe_sys.common.lambda_handler import MethodNotAllowed, apigw_response, normalize_event

# ── normalize_event ─────────────────────────────────────────────────


class TestNormalizeEvent:
    def test_direct_invoke_passthrough(self):
        event = {"job_parameters_b64": "abc", "trace_id": "t1"}
        assert normalize_event(event) == event

    def test_sns_unwraps_message(self):
        payload = {"job_parameters_b64": "abc"}
        event = {"Records": [{"Sns": {"Message": json.dumps(payload)}}]}
        assert normalize_event(event) == payload

    def test_sns_dict_message(self):
        payload = {"job_parameters_b64": "abc"}
        event = {"Records": [{"Sns": {"Message": payload}}]}
        assert normalize_event(event) == payload

    def test_apigw_v1_post(self):
        payload = {"job_parameters_b64": "abc"}
        event = {"httpMethod": "POST", "body": json.dumps(payload)}
        assert normalize_event(event) == payload

    def test_apigw_v1_get_rejected(self):
        event = {"httpMethod": "GET", "body": "{}"}
        with pytest.raises(MethodNotAllowed, match="GET"):
            normalize_event(event)

    def test_apigw_v1_dict_body(self):
        payload = {"job_parameters_b64": "abc"}
        event = {"httpMethod": "POST", "body": payload}
        assert normalize_event(event) == payload

    def test_apigw_v1_empty_body(self):
        event = {"httpMethod": "POST", "body": ""}
        assert normalize_event(event) == {}

    def test_apigw_v2_post(self):
        payload = {"job_parameters_b64": "abc"}
        event = {
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps(payload),
        }
        assert normalize_event(event) == payload

    def test_apigw_v2_get_rejected(self):
        event = {
            "requestContext": {"http": {"method": "GET"}},
            "body": "{}",
        }
        with pytest.raises(MethodNotAllowed, match="GET"):
            normalize_event(event)

    def test_apigw_v2_empty_body(self):
        event = {
            "requestContext": {"http": {"method": "POST"}},
            "body": "",
        }
        assert normalize_event(event) == {}


# ── apigw_response ──────────────────────────────────────────────────


class TestApigwResponse:
    def test_wraps_body(self):
        resp = apigw_response(200, {"status": "ok"})
        assert resp["statusCode"] == 200
        assert resp["headers"]["Content-Type"] == "application/json"
        assert json.loads(resp["body"]) == {"status": "ok"}

    def test_error_status(self):
        resp = apigw_response(500, {"status": "error", "error": "boom"})
        assert resp["statusCode"] == 500
