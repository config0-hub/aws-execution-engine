"""The S3 PutObject call of each result-marker writer, argument by argument.

The two writers differ on purpose. The finalizer creates the marker only when
none exists and names a content type. ``write_result`` sends neither argument,
so S3 stores ``binary/octet-stream``. For a successful run openci-tf accepts
that type or ``application/octet-stream``, and refuses ``application/json``.

``boto3.client`` is patched on the boto3 module, so these tests do not depend
on which engine module makes the client.
"""

from unittest.mock import MagicMock, patch

from aws_exe_sys.common.result_writer import ExecutionResult, StepResult, write_result
from aws_exe_sys.finalizer.handler import handler as finalizer_handler

DONE_ENDPOINT = "s3://done-bucket/trg-001/result.json"

FALLBACK_BODY = rb"""{
  "trigger_id": "trg-001",
  "status": "failed",
  "steps": [],
  "error": "codebuild_succeeded_without_result: terminal_context={\"outcome\":\"succeeded\"}"
}"""

WORKER_BODY = rb"""{
  "trigger_id": "trg-001",
  "status": "succeeded",
  "steps": [
    {
      "step_name": "step-0",
      "status": "succeeded",
      "exit_code": 0,
      "duration_seconds": 0.5,
      "output": "ok\n"
    }
  ]
}"""


def test_finalizer_put_object_arguments_are_pinned():
    s3_client = MagicMock()

    with patch("boto3.client", return_value=s3_client):
        response = finalizer_handler(
            {
                "trigger_id": "trg-001",
                "done_endpoint": DONE_ENDPOINT,
                "terminal_context": {"outcome": "succeeded"},
            }
        )

    assert response == {"status": "created", "trigger_id": "trg-001"}
    s3_client.put_object.assert_called_once_with(
        Bucket="done-bucket",
        Key="trg-001/result.json",
        Body=FALLBACK_BODY,
        ContentType="application/json",
        IfNoneMatch="*",
    )


def test_write_result_sends_no_content_type_and_no_if_none_match():
    s3_client = MagicMock()
    result = ExecutionResult(
        trigger_id="trg-001",
        status="succeeded",
        steps=[
            StepResult(step_name="step-0", status="succeeded", exit_code=0, duration_seconds=0.5, output="ok\n"),
        ],
    )

    with patch("boto3.client", return_value=s3_client):
        key = write_result(DONE_ENDPOINT, result)

    assert key == "trg-001/result.json"
    s3_client.put_object.assert_called_once_with(
        Bucket="done-bucket",
        Key="trg-001/result.json",
        Body=WORKER_BODY,
    )
