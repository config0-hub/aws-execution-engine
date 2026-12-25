# Repository structure

```text
aws-exe-sys/
├── aws_exe_sys/
│   ├── common/
│   │   ├── payload.py          # SimplePayload + validation
│   │   ├── lambda_handler.py    # event normalization helpers
│   │   ├── result_writer.py     # ExecutionResult schema, S3 URI parser + S3 writer
│   │   ├── sops.py             # sops decrypt path
│   │   ├── callback.py         # best-effort completion callback
│   │   └── subprocess_runner.py # command execution helpers + the execution deadline
│   ├── init_job/
│   │   ├── handler.py          # API/Lambda entry for dispatch
│   │   ├── validate.py         # preflight resource checks
│   │   └── dispatcher.py       # Lambda/Step Functions dispatch targets
│   ├── finalizer/
│   │   └── handler.py          # atomic missing-result fallback
│   └── worker/
│       ├── handler.py          # worker Lambda entry
│       ├── run.py              # execute payload commands and write result
│       └── entrypoint.sh
├── infra/
│   ├── 00-bootstrap
│   ├── 01-ecr                  # tenant image repository, applied before 02-deploy
│   └── 02-deploy
├── tests/
│   ├── integration/
│   ├── smoke/
│   ├── unit/
│   └── testdata/
├── docs/
├── scripts/
│   ├── build-release-zip.sh    # standalone public artifact build
│   ├── build-zip.sh            # private compatibility build
│   ├── generate_tfvars.sh      # write terraform.tfvars for infra/02-deploy
│   └── mirror-image.sh         # copy the public image into the tenant ECR repository
└── .github/workflows/
```

## Entry points

- `aws_exe_sys.init_job.handler.handler`
- `aws_exe_sys.worker.handler.handler`
- `aws_exe_sys.finalizer.handler.handler`
