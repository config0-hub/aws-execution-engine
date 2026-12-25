"""The label the finalizer stores when the Step Functions state itself times out.

The timeout table of the engine run-cycle contract names this label.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from aws_exe_sys.finalizer.handler import handler


@pytest.mark.parametrize(
    "cause",
    [
        pytest.param("", id="empty-cause"),
        # No timeout word here: the label must come from the error name.
        pytest.param("The state did not finish.", id="text-cause"),
    ],
)
def test_states_timeout_is_classified_as_timed_out(cause):
    s3_client = MagicMock()

    with patch("boto3.client", return_value=s3_client):
        handler(
            {
                "trigger_id": "trg-001",
                "done_endpoint": "s3://done-bucket/trg-001/result.json",
                "terminal_context": {"Error": "States.Timeout", "Cause": cause},
            }
        )

    marker = json.loads(s3_client.put_object.call_args.kwargs["Body"])
    assert marker["status"] == "failed"
    assert marker["error"].startswith("codebuild_timed_out_without_result:")
