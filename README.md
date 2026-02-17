# Employee Onboarding and Offboarding Automation

Automation prototype for employee lifecycle management (Google Workspace). Supports onboarding and offboarding modes with dry-run and structured logging.

## Requirements

- **Python 3.8+** (no external dependencies; uses only standard library: `csv`, `logging`, `argparse`, `random`, `secrets`).

## Setup

1. Clone or extract the project.
2. Ensure Python 3 is available:

   ```bash
   python3 --version
   ```

3. (Optional) Use a virtual environment:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate   # Linux/macOS
   ```

4. No `pip install` is required for the mock prototype.

## Usage

### Onboarding

Reads `employees.csv` (or another CSV with the same columns), creates users (mock), places them in an Org Unit, adds them to groups, assigns a license, provisions Slack / ClickUp / GitHub when `needsSlack` / `needsClickUp` / `needsGitHub` are true, generates a temporary password, and writes results to `onboarding_results.csv`.

```bash
# Dry run (no changes, only logs planned actions)
python3 main.py --mode onboard --file employees.csv --dry-run

# Live run (mock API calls; in production would call Google Admin SDK)
python3 main.py --mode onboard --file employees.csv
```

### Offboarding

Reads `offboarding.csv`, and by default processes only rows where **approved** is true/yes/1 (manager approval). Then suspends users, forces sign-out, removes from groups, removes licenses, transfers Drive ownership to the specified email, and writes results to `offboarding_results.csv`. On step failure, reversible actions are rolled back for that user.

```bash
# Dry run (only approved rows)
python3 main.py --mode offboard --file offboarding.csv --dry-run

# Live run
python3 main.py --mode offboard --file offboarding.csv

# Process all rows without requiring approval (e.g. legacy CSV)
python3 main.py --mode offboard --file offboarding.csv --no-require-approval
```

## Input Files

- **Onboarding:** See `employees.csv`. Required columns: firstName, lastName, personalEmail, startDate, department, role, managerEmail, location, needsSlack, needsClickUp, needsGitHub.
- **Offboarding:** See `offboarding.csv`. Required columns: email, lastDay, reasonCode, deviceReturnStatus, transferToEmail. When approval is required (default), include **approved** (true/yes/1 to process the row). Use `--no-require-approval` to process all rows without checking approval.

## Output

- **Onboarding:** `onboarding_results.csv` — columns: email, status, reason, temporaryPassword. Status: **Success**, **Dry-run success** (successful dry-run only; does not trigger idempotency skip), **Failed**, or **Skipped** (already onboarded).
- **Offboarding:** `offboarding_results.csv` — columns: email, status, reason. Status: **Success**, **Dry-run success**, **Failed**, or **Skipped** (already offboarded).
- **Idempotency:** Only status **Success** (not "Dry-run success") is treated as "already processed" — so a dry-run does not cause the next live run to skip those users. If a user already has **Success** in the result file, the script skips them (logs "… already onboarded/offboarded … Skipped."). Results are merged with the existing file when writing.
- **Logs:** `logs/onboarding.log` (onboard mode) or `logs/offboarding.log` (offboard mode), plus stdout (all actions and errors).

## Permissions (Production Google Workspace)

When replacing the mock client with real Google Admin SDK calls, the service account or delegated admin needs:

- **Directory API:** `https://www.googleapis.com/auth/admin.directory.user`, `admin.directory.group.member`, `admin.directory.orgunit` (create/update user, add to group, move OU).
- **Licensing API:** `https://www.googleapis.com/auth/apps.licensing` (assign/revoke licenses).
- **Drive API** (for transfer): domain-wide delegation or Drive scope to transfer ownership.

Use a service account with domain-wide delegation and impersonate a super-admin, or run as a dedicated admin user with the above scopes. Store credentials securely (e.g. environment variable or secret manager); never commit them to the repo.

## Design and Runbook

- **Design:** See [DESIGN.md](DESIGN.md) for source of truth, naming conventions, Org Units, groups, full onboarding/offboarding flows, and controls (manager approval, dry run, idempotency, audit, rollback).
- **Runbook:** Run with `--dry-run` first; check the log file in `logs/` and results CSV; then run without `--dry-run`. On failure, fix input or environment and re-run; batch continues for other users.
