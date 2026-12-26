#!/usr/bin/env bash
set -euo pipefail

PASSED=0
FAILED=0

pass() {
	echo "PASS: $1"
	PASSED=$((PASSED + 1))
}
fail() {
	echo "FAIL: $1"
	FAILED=$((FAILED + 1))
}

for var in PREFIX AWS_REGION; do
	if [ -z "${!var:-}" ]; then
		echo "ERROR: $var is not set" >&2
		exit 1
	fi
done

INTERNAL_BUCKET="${BUCKET_PREFIX:-$PREFIX}-internal"
DONE_BUCKET="${BUCKET_PREFIX:-$PREFIX}-done"

for SUFFIX in init-job worker finalizer; do
	FUNC="${PREFIX}-${SUFFIX}"
	if err="$(aws lambda get-function --function-name "$FUNC" --region "$AWS_REGION" 2>&1 >/dev/null)"; then
		pass "Lambda $FUNC exists"
	else
		fail "Lambda $FUNC not found: $err"
	fi
done

# The bucket and CodeBuild checks use stdout, so their stderr goes to a file.
errfile="$(mktemp)"
trap 'rm -f "$errfile"' EXIT

for BUCKET in "$INTERNAL_BUCKET" "$DONE_BUCKET"; do
	if aws s3api head-bucket --bucket "$BUCKET" --region "$AWS_REGION" 2>"$errfile"; then
		pass "S3 bucket $BUCKET exists"
	else
		fail "S3 bucket $BUCKET not found: $(<"$errfile")"
	fi
done

# A missing project is not an error: AWS exits 0 and lists its name under projectsNotFound.
if ! out="$(aws codebuild batch-get-projects --names "${PREFIX}-worker" --region "$AWS_REGION" --query 'projects[].name' --output text 2>"$errfile")"; then
	fail "CodeBuild project ${PREFIX}-worker not found: $(<"$errfile")"
elif [ "$out" = "${PREFIX}-worker" ]; then
	pass "CodeBuild project ${PREFIX}-worker exists"
else
	fail "CodeBuild project ${PREFIX}-worker not found"
fi

if err="$(aws stepfunctions describe-state-machine --state-machine-arn "arn:aws:states:${AWS_REGION}:$(aws sts get-caller-identity --query Account --output text):stateMachine:${PREFIX}-codebuild" --region "$AWS_REGION" 2>&1 >/dev/null)"; then
	pass "Step Functions state machine ${PREFIX}-codebuild exists"
else
	fail "Step Functions state machine ${PREFIX}-codebuild not found: $err"
fi

echo ""
echo "Results: $PASSED passed, $FAILED failed"

if [ "$FAILED" -gt 0 ]; then
	exit 1
fi
