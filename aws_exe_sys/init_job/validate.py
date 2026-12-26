"""Resource validation for SimplePayload fields."""

import logging
from urllib.parse import urlparse

import boto3
from botocore.exceptions import ClientError

from aws_exe_sys.common.payload import SimplePayload

logger = logging.getLogger("init_job.validate")

# A HeadObject error has no body, so botocore gives the HTTP status, "404", as
# the code for a missing object and for a missing bucket. An answer with a body
# names the missing bucket.
_S3_NOT_FOUND_CODES = frozenset({"404", "NoSuchBucket"})


def validate_payload_resources(payload: SimplePayload) -> list[str]:
    """Check that referenced AWS resources exist.

    Returns a list of error strings (empty if all resources are reachable).
    """
    errors: list[str] = []

    # Verify S3 package object exists
    parsed = urlparse(payload.s3_package_uri)
    bucket = parsed.netloc
    key = parsed.path.lstrip("/")

    s3 = boto3.client("s3")
    try:
        s3.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        logger.error(
            "head_object failed: trigger_id=%s uri=%s code=%s",
            payload.trigger_id,
            payload.s3_package_uri,
            code,
        )
        if code in _S3_NOT_FOUND_CODES:
            errors.append(f"S3 object not found: {payload.s3_package_uri}")
        elif code == "403":
            # The role cannot list the bucket, so S3 answers 403 for a missing key too.
            errors.append(f"S3 object not found or not readable (403): {payload.s3_package_uri}")
        else:
            errors.append(f"S3 object check failed ({code}): {payload.s3_package_uri}")

    # Verify SSM parameter exists when sops_type is "ssm"
    if payload.sops_type == "ssm" and payload.sops_path:
        ssm = boto3.client("ssm")
        try:
            ssm.get_parameter(Name=payload.sops_path, WithDecryption=False)
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            logger.error(
                "get_parameter failed: trigger_id=%s path=%s code=%s",
                payload.trigger_id,
                payload.sops_path,
                code,
            )
            if code == "ParameterNotFound":
                errors.append(f"SSM parameter not found: {payload.sops_path}")
            else:
                errors.append(f"SSM parameter check failed ({code}): {payload.sops_path}")

    return errors
