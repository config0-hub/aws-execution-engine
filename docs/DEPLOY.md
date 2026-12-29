# Deployment (optional)

The repo includes Terraform in `infra/` for deploying the generic engine API.

## Directory layout

- `infra/00-bootstrap`: S3 bucket for remote state. Optional; no step below uses it.
- `infra/01-ecr`: tenant ECR repository that mirrors the published `ghcr.io/config0-hub/aws-execution-engine` image.
- `infra/02-deploy`: Lambda, API Gateway, S3, IAM, CodeBuild, and Step Functions resources.

## Before upgrading a shared engine

**Upgrade affected result readers first**, including every hosted and standalone `openci-cf`
installation that uses this engine. On receiving a valid timeout result, older readers can allow
another change while CloudFormation is still updating or deleting the stack. The engine now
shortens long errors, so these readers can accept timeout results they previously rejected.

Before upgrading the engine, test timeout results with both short and long error messages
after a confirmed apply or destroy. Verify that hosted runs retain the stack lock and standalone
runs keep the submission open until reconciliation.

## Minimal local flow

Set `AWS_REGION` first. `task ecr:mirror` stops without it, and step 4 reads it. `task ecr:apply` does
not use it: `tofu` takes the region from `TF_VAR_aws_region` or `infra/01-ecr/terraform.tfvars`, or asks
for it:

```bash
export AWS_REGION="<region>"
```

These steps keep the state in local files, one in each `infra/` folder you apply. If you want remote
state, `infra/00-bootstrap` creates a bucket for it, and you add the `backend "s3"` block yourself.

1. Build the public release artifacts and upload them to S3:

   ```bash
   bash scripts/build-release-zip.sh
   ```

   `engine.zip` contains all three handlers: `init_job`, `worker`, and `finalizer`.

2. Prepare the engine artifact references:
   - `project_prefix`
   - `kms_key_arn`
   - `engine_zip_s3_bucket`
   - `engine_zip_s3_key`
   - `sops_age_layer_s3_key`
3. Create the ECR repo and mirror the engine image (required before `02-deploy` - its plan
   fails loud when no `latest` image exists in the `aws-execution-engine` ECR repo):

   ```bash
   task ecr:apply
   task ecr:mirror
   ```

4. Set `engine_image_uri` to the full URI of the image mirrored in step 3, including the tag. Generate Terraform vars and deploy:

```bash
cd infra/02-deploy
cat > terraform.tfvars <<EOF
project_prefix        = "xe"
kms_key_arn           = "arn:aws:kms:..."
engine_zip_s3_bucket  = "<bucket>"
engine_zip_s3_key     = "engine.zip"
engine_image_uri      = "<account-id>.dkr.ecr.<region>.amazonaws.com/aws-execution-engine:latest"
sops_age_layer_s3_key = "sops-age-layer.zip"

# Optional: grant access to caller-managed package/result buckets.
additional_package_bucket_arns = ["arn:aws:s3:::my-package-bucket"]
additional_result_bucket_arns  = ["arn:aws:s3:::my-result-bucket"]
EOF
tofu init
tofu apply
```

By default, deployed roles read packages from `<project_prefix>-internal` and write results to
`<project_prefix>-done`. To give a new install globally unique bucket names, set
`bucket_prefix` in `infra/02-deploy/terraform.tfvars` (up to 54 characters). Only these two
names change. Keep the same value on updates to avoid replacing buckets. Set
`BUCKET_PREFIX` to that value when running `tests/smoke/test_deploy.sh`.
Configure the additional bucket ARN lists when payloads use other buckets.

`init_job`, `worker` and `finalizer` each carry an `aws_lambda_function_event_invoke_config` with
`maximum_retry_attempts = 0`: the Lambda service never re-invokes a dead engine Lambda. A Lambda
that dies anyway is reported to the `<project_prefix>-lambda-failures` SQS queue, for people to
see; the caller fails its own order when no result marker arrives.

## CodeBuild orchestration

Deployments provision:

- `<project_prefix>-codebuild`: Standard Step Functions state machine
- `<project_prefix>-worker`: managed CodeBuild worker project
- `<project_prefix>-finalizer`: missing-result fallback Lambda

Terraform wires `AWS_EXE_SYS_CODEBUILD_STATE_MACHINE_ARN` into `init_job`. CodeBuild submission is accepted
when `StartExecution` succeeds. The workflow then waits for CodeBuild and invokes the finalizer. The worker
writes the detailed result; the finalizer only conditionally creates a missing failed result.

Useful outputs are `codebuild_state_machine_arn`, `codebuild_state_machine_name`, and
`finalizer_function_name`. These are operator metadata and are not caller payload fields.

After [upgrading affected readers](#before-upgrading-a-shared-engine), deploy and directly test
the finalizer and state machine, then update the `init_job`
environment/role and publish the dispatcher switch. For rollback, restore direct CodeBuild dispatch and its
scoped `codebuild:StartBuild` permission; do not alter existing terminal markers.

If you do not use the Terraform deployment, you must provision the state machine/finalizer and set the
dispatch environment variables yourself:

- `AWS_EXE_SYS_WORKER_LAMBDA`
- `AWS_EXE_SYS_CODEBUILD_STATE_MACHINE_ARN`
- `AWS_EXE_SYS_CODEBUILD_COMPUTE_TYPE`, which `init_job` reads when a `codebuild` payload has no `compute_type`

See `infra/` for full module details.
