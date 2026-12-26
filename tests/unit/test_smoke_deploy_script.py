"""The deploy smoke script runs every check to its end under ``set -euo pipefail``.

``tests/smoke/test_deploy.sh`` is run against a stub ``aws`` on PATH, so no AWS
account is touched. The stub answers each call the script makes as a healthy
engine would, and a call named in ``STUB_AWS_FAIL`` answers as a missing resource.
"""

import os
from pathlib import Path
import shutil
import subprocess

import pytest

SMOKE_SCRIPT = Path(__file__).resolve().parents[1] / "smoke" / "test_deploy.sh"

PREFIX = "smoke"
REGION = "us-east-1"

# Answers for a healthy engine. Any call the stub does not know fails loud.
_STUB_AWS = r"""#!/usr/bin/env bash
call="$1 $2"
for arg in "$@"; do
	if [ "$arg" = "${STUB_AWS_FAIL:-}" ]; then
		echo "stub aws: $call $arg not found" >&2
		exit 254
	fi
done
case "$call" in
"lambda get-function" | "stepfunctions describe-state-machine")
	exit 0
	;;
"s3api head-bucket")
	echo '{"BucketRegion": "us-east-1"}'
	exit 0
	;;
"codebuild batch-get-projects")
	shift 2
	while [ $# -gt 0 ]; do
		case "$1" in
		--names) name="$2" ;;
		--query) query="$2" ;;
		--output) output="$2" ;;
		esac
		shift
	done
	if [ -z "${name:-}" ] || [ "${query:-}" != "projects[].name" ] || [ "${output:-}" != "text" ]; then
		echo "stub aws: batch-get-projects needs --names, --query and --output text" >&2
		exit 2
	fi
	echo "$name"
	exit 0
	;;
"sts get-caller-identity")
	echo "123456789012"
	exit 0
	;;
esac
echo "stub aws: unexpected call: $*" >&2
exit 99
"""

# A healthy engine without its CodeBuild project. AWS answers that call with
# success and an empty ``projects`` list, so the query gives no text.
_MISSING_PROJECT_AWS = _STUB_AWS.replace('echo "$name"', 'echo ""')

# Answers every call as the AWS CLI does when the session token has expired.
_EXPIRED_TOKEN_AWS = r"""#!/usr/bin/env bash
printf '\nAn error occurred (ExpiredToken) when calling the %s operation: The security token is expired\n' "$2" >&2
exit 254
"""


def _run(
    tmp_path: Path, fail_on: str = "", stub_aws: str = _STUB_AWS, tools_path: str = os.environ["PATH"]
) -> subprocess.CompletedProcess[str]:
    stub = tmp_path / "aws"
    stub.write_text(stub_aws)
    stub.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{tools_path}",
        "PREFIX": PREFIX,
        "AWS_REGION": REGION,
        "STUB_AWS_FAIL": fail_on,
    }
    return subprocess.run(["bash", str(SMOKE_SCRIPT)], env=env, capture_output=True, text=True, timeout=30)


def test_bucket_prefix_only_changes_the_two_bucket_checks(tmp_path, monkeypatch):
    monkeypatch.setenv("BUCKET_PREFIX", "unique")
    proc = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "S3 bucket unique-internal" in proc.stdout
    assert "S3 bucket unique-done" in proc.stdout
    assert f"Lambda {PREFIX}-worker" in proc.stdout


def test_healthy_engine_runs_every_check_and_exits_zero(tmp_path):
    proc = _run(tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.count("PASS: ") == 7, proc.stdout
    assert "FAIL: " not in proc.stdout
    # The answer of each head-bucket call is shown.
    assert proc.stdout.count('{"BucketRegion": "us-east-1"}') == 2, proc.stdout
    assert proc.stdout.rstrip().endswith("Results: 7 passed, 0 failed"), proc.stdout


@pytest.mark.parametrize(
    "fail_on, failed_check",
    [
        (f"{PREFIX}-init-job", f"FAIL: Lambda {PREFIX}-init-job not found"),
        (f"{PREFIX}-done", f"FAIL: S3 bucket {PREFIX}-done not found"),
    ],
)
def test_one_failed_check_runs_to_the_end_and_exits_non_zero(tmp_path, fail_on, failed_check):
    proc = _run(tmp_path, fail_on=fail_on)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert failed_check in proc.stdout
    assert proc.stdout.count("PASS: ") == 6, proc.stdout
    assert proc.stdout.count("FAIL: ") == 1, proc.stdout
    assert proc.stdout.rstrip().endswith("Results: 6 passed, 1 failed"), proc.stdout


def test_expired_token_error_is_printed(tmp_path):
    proc = _run(tmp_path, stub_aws=_EXPIRED_TOKEN_AWS)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    for old_text in (
        f"FAIL: Lambda {PREFIX}-init-job not found",
        f"FAIL: Lambda {PREFIX}-worker not found",
        f"FAIL: Lambda {PREFIX}-finalizer not found",
        f"FAIL: S3 bucket {PREFIX}-internal not found",
        f"FAIL: S3 bucket {PREFIX}-done not found",
        f"FAIL: CodeBuild project {PREFIX}-worker not found",
        f"FAIL: Step Functions state machine {PREFIX}-codebuild not found",
    ):
        assert old_text in proc.stdout
    # Read stdout only: the script's nested sts call already prints its error to stderr.
    assert proc.stdout.count("(ExpiredToken)") == 7, proc.stdout
    assert proc.stdout.rstrip().endswith("Results: 0 passed, 7 failed"), proc.stdout


def test_missing_codebuild_project_fails(tmp_path):
    proc = _run(tmp_path, stub_aws=_MISSING_PROJECT_AWS)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert f"FAIL: CodeBuild project {PREFIX}-worker not found" in proc.stdout.splitlines()
    assert proc.stdout.count("PASS: ") == 6, proc.stdout
    assert proc.stdout.count("FAIL: ") == 1, proc.stdout
    assert proc.stdout.rstrip().endswith("Results: 6 passed, 1 failed"), proc.stdout


def test_codebuild_check_runs_without_python3(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("bash", "mktemp", "rm"):
        (tools / name).symlink_to(shutil.which(name))
    assert shutil.which("python3", path=str(tools)) is None

    proc = _run(tmp_path, tools_path=str(tools))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"PASS: CodeBuild project {PREFIX}-worker exists" in proc.stdout.splitlines()
    assert proc.stdout.rstrip().endswith("Results: 7 passed, 0 failed"), proc.stdout
