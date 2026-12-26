variable "project_prefix" {
  description = "Resource name prefix (e.g. 'aws-exe-sys'). REQUIRED — no random generation."
  type        = string

  validation {
    condition     = length(var.project_prefix) > 0
    error_message = "project_prefix is required. The installer does not generate random names."
  }
}

variable "bucket_prefix" {
  description = "Optional prefix for the internal and done S3 buckets. Defaults to project_prefix."
  type        = string
  default     = ""
  nullable    = false

  validation {
    condition     = length(var.bucket_prefix) <= 54
    error_message = "bucket_prefix must leave room for -internal within the 63 character S3 limit."
  }
}

variable "lambda_memory" {
  description = "Default Lambda memory in MB (0 = use per-function defaults)"
  type        = number
  default     = 0
}

variable "lambda_timeout" {
  description = "Default Lambda timeout in seconds (0 = use per-function defaults)"
  type        = number
  default     = 0
}

variable "codebuild_compute_type" {
  description = "CodeBuild compute type (empty = BUILD_GENERAL1_SMALL)"
  type        = string
  default     = ""
}

variable "kms_key_arn" {
  description = "KMS key ARN for worker decryption of SOPS-encrypted credentials"
  type        = string
}

# --- Deploy artifact pointers (produced by scripts/build-release-zip.sh, or by scripts/build-zip.sh in the private release system) ---

variable "engine_zip_s3_bucket" {
  description = "S3 bucket holding the engine deploy artifacts (engine.zip and sops-age-layer.zip)."
  type        = string
}

variable "engine_zip_s3_key" {
  description = "S3 key for engine.zip (aws_exe_sys/ source + pip deps). Serves direct mode only (the direct-mode buildspec pulls it); the Lambdas and CodeBuild default mode run the engine ECR image."
  type        = string
}

variable "engine_image_uri" {
  description = "Full ECR image URI (repo URL + tag, e.g. '<ecr repo url>:latest') run by the three engine Lambdas as container images."
  type        = string
}

variable "sops_age_layer_s3_key" {
  description = "S3 key for sops-age-layer.zip. Published as a Lambda layer that no Lambda uses: the engine image has sops and age."
  type        = string
}

variable "engine_ecr_repository_name" {
  description = "Name of the tenant ECR repository holding the engine image (created by infra/01-ecr). CodeBuild runs its :latest tag."
  type        = string
  default     = "aws-execution-engine"
}

variable "additional_package_bucket_arns" {
  description = "Additional S3 bucket ARNs from which callers may supply execution packages."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for arn in var.additional_package_bucket_arns : can(regex("^arn:(aws|aws-us-gov|aws-cn):s3:::[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", arn))
    ])
    error_message = "Every package bucket value must be an S3 bucket ARN without an object suffix."
  }
}

variable "s3_log_bucket_name" {
  description = "S3 bucket for CodeBuild build logs (written under codebuild/logs/). Empty disables S3 logs."
  type        = string
  default     = ""
}

variable "additional_result_bucket_arns" {
  description = "Additional S3 bucket ARNs to which workers may write terminal results."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for arn in var.additional_result_bucket_arns : can(regex("^arn:(aws|aws-us-gov|aws-cn):s3:::[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", arn))
    ])
    error_message = "Every result bucket value must be an S3 bucket ARN without an object suffix."
  }
}
