mock_provider "aws" {}

variables {
  project_prefix        = "example"
  kms_key_arn           = "arn:aws:kms:us-east-1:123456789012:key/example"
  engine_zip_s3_bucket  = "example-package"
  engine_zip_s3_key     = "engine.zip"
  sops_age_layer_s3_key = "layer.zip"
  engine_image_uri      = "example:latest"
}

run "default_names" {
  command = plan
  plan_options {
    target = [aws_s3_bucket.internal, aws_s3_bucket.done]
  }
  assert {
    condition     = aws_s3_bucket.internal.bucket == "example-internal" && aws_s3_bucket.done.bucket == "example-done"
    error_message = "Existing installs must keep both bucket names."
  }
}

run "custom_names" {
  command = plan
  plan_options {
    target = [aws_s3_bucket.internal, aws_s3_bucket.done]
  }
  variables {
    bucket_prefix = "example-engine-123456789012"
  }
  assert {
    condition     = aws_s3_bucket.internal.bucket == "example-engine-123456789012-internal" && aws_s3_bucket.done.bucket == "example-engine-123456789012-done" && local.prefix == "example"
    error_message = "Only the bucket names should use the custom prefix."
  }
}

run "too_long" {
  command = plan
  plan_options {
    target = [aws_s3_bucket.internal, aws_s3_bucket.done]
  }
  variables {
    bucket_prefix = "1234567890123456789012345678901234567890123456789012345"
  }
  expect_failures = [var.bucket_prefix]
}
