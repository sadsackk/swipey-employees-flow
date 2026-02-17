# Employee Onboarding and Offboarding — Design Document

## 1. Source of Truth

**Employees:** CSV files are the source of truth.

- **Onboarding:** `employees.csv` — one row per new hire. Required fields: firstName, lastName, personalEmail, startDate, department, role, managerEmail, location, needsSlack, needsClickUp, needsGitHub.
- **Offboarding:** `offboarding.csv` — one row per leaver. Required fields: email, lastDay, reasonCode, deviceReturnStatus, transferToEmail, approved (true/yes/1 = manager approved).

---

## 2. Account Standards

**Email naming:** `{firstName}.{lastName}@swipey.com` (lowercase, no spaces).

**Org Unit (OU) structure:**

- Fixed format: `/Department/{department}/Role/{role}` (e.g. `/Department/engineering/Role/devops`, `/Department/hr/Role/designer`).
- `department` and `role` come from the CSV; spaces are replaced with hyphens, casing is lowercased.
- Every user is placed in exactly one OU according to their department and role.

**Group naming rules:**

- By role: `{role}-team@swipey.com` (e.g. `devops-team@swipey.com`, `designer-team@swipey.com`). Role from CSV is lowercased and spaces replaced with hyphens.
- Company-wide: `all-hands@swipey.com`.

All groups are created in advance; the script only adds members.

---

## 3. Onboarding Workflow

1. **Validate** input row (required fields, email format, startDate format).
2. **Create user** in Google Workspace (primary email, name, org unit).
3. **Place in correct Org Unit** (derived from department and role: `/Department/{department}/Role/{role}`).
4. **Add to required groups** (role group + all-hands).
5. **Assign license** (e.g. Google Workspace Enterprise).
6. **Generate temporary password** (or send invite link); store in results for secure handover.
7. **Enforce MFA** — assumed enabled at Google Workspace level (domain/OU policy); not a script step.
8. **Provision Slack / ClickUp / GitHub** when the CSV flags `needsSlack`, `needsClickUp`, `needsGitHub` are true (mock provisioning in the prototype; in production, call Slack/ClickUp/GitHub APIs or IdP).
9. **Send welcome email** to personal email and manager.

Output: one row in `onboarding_results.csv` per input row (email, status, reason, temporaryPassword or invite link).

---

## 4. Offboarding Workflow

1. **Validate** input row (email, transferToEmail, lastDay, etc.).
2. **Suspend user** immediately (disable login).
3. **Force sign out** of all sessions (revoke tokens / sign out everywhere).
4. **Reset password** (reduces risk if account is later unsuspended).
5. **Revoke tokens and app passwords** (handled with force sign out / Admin API).
6. **Remove from all groups** (prevents access to shared resources).
7. **Remove licenses** (reclaim license).
8. **Transfer Drive ownership** of user’s files to transferToEmail (manager or delegate).
9. **Configure email delegation or forwarding** (e.g. forward to manager, or auto-reply).
10. **Set Gmail auto-reply** (e.g. “I no longer work at Swipey; contact …”).
11. **Archive logs** (export audit logs for the user to cold storage).

Output: one row in `offboarding_results.csv` per input row (email, status, reason).

---

## 5. Controls and Safety

- **Manager approval:** Offboarding MUST require approval unless `--no-require-approval` is used. The script checks the **approved** column. Rows without approval are skipped with "Failed" status.

- **Dry run mode:** `--dry-run` logs all planned actions without calling API methods. Used for every change before first production run.

- **Idempotent execution:** The script uses the result files as the source of truth for already-processed users.
**Onboarding:** At start it loads `onboarding_results.csv`. If a user already has status **Success**, the script skips all steps, logs at level **SKIPPED** the message `User {email} already onboarded`. No API calls are made for skipped users.
**Offboarding:** Same with `offboarding_results.csv`
In production, the same pattern applies using real API checks or a persisted store; the prototype uses the CSV result files.

- **Audit logging:** Every action is logged with timestamp, level, and message. Logs go to `logs/onboarding.log` or `logs/offboarding.log`. A custom log level **SKIPPED** is used when a user is skipped for idempotency (already onboarded/offboarded).

- **Rollback:** **Onboarding:** On any step failure the script rolls back reversible steps for that user in reverse order: remove license, remove from groups, move to root OU, delete user. Email/welcome and provisioning steps are not undone. **Offboarding:** On failure, reversible steps are undone (re-assign license, restore to default groups, unsuspend). Drive transfer and steps after it are never rolled back. **Full revert after Drive transfer:** Manual process.

---

## 6. Prototype Scope

The current prototype uses a **mock** client (no real API calls). It implements the full workflows. **Rollback:** Onboarding and offboarding both track completed steps per user; on any step failure the script runs rollback (onboarding: remove license, remove from groups, move to root OU, delete user; offboarding: re-assign license, restore groups, unsuspend). Idempotency is implemented by reading the result CSV files; users with status **Success** are skipped (log level **SKIPPED**). In production, real API calls would replace the mock.
