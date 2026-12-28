---
runner: make
all: check
---

<!-- devloop: 0.242.0 508737215 -->
# Checks

| Class | Per-file | Whole | Files | Duration | Blocking | Status |
|---|---|---|---|---|---|---|
| format | fmt-file | fmt | haushalt/**/*.py, tests/**/*.py, haushalt/static/*.js, haushalt/static/*.css | 1s | yes | filled |
| lint | lint-file | lint | haushalt/**/*.py, tests/**/*.py, haushalt/static/*.js, haushalt/static/*.css | 1s | yes | filled |
| types | - | types | haushalt/**/*.py, tests/**/*.py | 1s | yes | filled |
| unit | test-file | test-unit | haushalt/**/*.py, tests/**/*.py | 1s | yes | filled |
| integration | - | test-integration | haushalt/**/*.py, tests/**/*.py | 4s | yes | filled |
| end-to-end | - | test-e2e | haushalt/**, tests/**/*.py | 3s | yes | filled |
| secrets | - | scan-secrets | - | 1s | yes | filled |
| dependencies | - | scan-deps | uv.lock, package-lock.json | 1s | no | filled |
| code-security | - | scan-code | haushalt/** | 5s | no | filled |

## Running a single test

make test-one NAME=<test name>

## What these checks do not cover

- The Swift helper `helper/reminders.swift` is not run on GitHub. Its test runs on a
  Mac when asked for, see the head of `tests/test_helper_mac.py`.
- Real Apple Reminders, launchd and iCloud Drive are stood in for.
- The type check covers Python only; the page's code is too small.
- dependencies and code-security ask an outside service and do not block a merge.
  `osv-scanner.toml` names the advisories left in development tools.
- secrets scans the git history, not files that are not committed.

## Services that must be running

make services-up
