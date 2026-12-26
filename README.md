# aws-exe-sys

`aws_exe_sys` is a small AWS-native execution adapter.

It provides a caller-facing flow:

1. `init_job` receives a payload and dispatches to a target.
2. The selected runtime writes an `ExecutionResult` to S3.

CodeBuild requests are owned by a Standard Step Functions workflow, which waits for the build and invokes a
fallback finalizer so a pre-worker CodeBuild failure cannot leave the caller waiting forever.

Supported execution targets:
- `lambda`
- `codebuild`

## Supported payload

| Field | Required | Description |
|---|---|---|
| `trigger_id` | Yes | Correlation ID for the run |
| `s3_package_uri` | Yes | `s3://` path to `exec.zip` |
| `sops_type` | No | `null`, `ssm`, or `kms` |
| `sops_path` | No | Required when `sops_type == "ssm"` |
| `commands_b64` | Yes | Base64 JSON array of shell commands |
| `done_endpoint` | Yes | `s3://` path for the final marker |
| `execution_target` | Yes | `lambda` or `codebuild` |
| `timeout_seconds` | Yes | Overall execution timeout in seconds, a positive integer |

Four more fields are optional: `callback_url`, `callback_token`, `execution_mode` and `compute_type`.
The table in [`CONTRACT.md`](CONTRACT.md#submission) has the rule for every field.

Example:

```json
{
  "trigger_id": "job-123",
  "s3_package_uri": "s3://my-bucket/jobs/job-123/exec.zip",
  "sops_type": null,
  "sops_path": null,
  "commands_b64": "WyJlY2hvIGhlbGxvIl0=",
  "done_endpoint": "s3://my-done-bucket/job-123/result.json",
  "execution_target": "lambda",
  "timeout_seconds": 300
}
```

The Terraform deployment grants access to its managed package/result buckets by default.
Set `additional_package_bucket_arns` and `additional_result_bucket_arns` when using caller-managed buckets like those in the example.

## Runtime behavior

- `init_job` validates payload shape and references (`s3://...`, optional SSM key).
- `worker` downloads and unpacks the zip, applies SOPS if configured, then runs commands sequentially.
- `worker` writes a terminal `ExecutionResult` to `done_endpoint` on success or execution failure.
- For CodeBuild, Step Functions waits for the terminal build state and invokes `finalizer`.
- `finalizer` atomically creates only a missing failed fallback; it never overwrites a worker result.
- If the result cannot be persisted, the worker/finalizer raises instead of falsely reporting success.

See `CONTRACT.md` for the exact response and result schema.

## Required environment variables

The matching variable is required for each dispatch path:

- `AWS_EXE_SYS_WORKER_LAMBDA` (for `lambda` dispatch)
- `AWS_EXE_SYS_CODEBUILD_STATE_MACHINE_ARN` (for `codebuild` dispatch)
- `AWS_EXE_SYS_CODEBUILD_COMPUTE_TYPE` (for `codebuild` dispatch of a payload without `compute_type`)

The Terraform deployment also sets the managed package and result bucket names:

- `AWS_EXE_SYS_INTERNAL_BUCKET`
- `AWS_EXE_SYS_DONE_BUCKET`

## Build release artifacts

The standalone public build uses only Docker and public downloads:

```bash
bash scripts/build-release-zip.sh
```

It produces `dist/engine.zip` and `dist/sops-age-layer.zip`. The existing
`scripts/build-zip.sh` is reserved for compatibility with the private release system.

`docker/Dockerfile` builds the same runtime as a single image, published by `.github/workflows/image.yml` to `ghcr.io/config0-hub/aws-execution-engine`.

## Development

Run tests with Docker:

```bash
docker build -f docker/Dockerfile.test -t aws-exe-sys-tests .
docker run --rm aws-exe-sys-tests tests/unit/ -v
docker run --rm aws-exe-sys-tests tests/integration/ -v
```
