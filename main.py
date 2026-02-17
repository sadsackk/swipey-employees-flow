import csv
import logging
import argparse
import sys
import re
import random
import secrets
import string
import os

LOG_DIR = "logs"
LOG_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"
STATUS_SUCCESS = "Success"
STATUS_DRY_RUN_SUCCESS = "Dry-run success"
STATUS_FAILED = "Failed"
STATUS_SKIPPED = "Skipped"

# Step names for rollback tracking
STEP_CREATE_USER = "create_user"
STEP_PLACE_IN_ORG_UNIT = "place_in_org_unit"
STEP_ADD_TO_GROUPS = "add_to_groups"
STEP_ASSIGN_LICENSE = "assign_license"
STEP_SUSPEND = "suspend"
STEP_FORCE_SIGN_OUT = "force_sign_out"
STEP_REMOVE_FROM_GROUPS = "remove_from_groups"
STEP_REMOVE_LICENSES = "remove_licenses"

# Custom log level for idempotency skip (between INFO 20 and WARNING 30)
SKIPPED_LEVEL = 25
logging.addLevelName(SKIPPED_LEVEL, "SKIPPED")

def _logger_skipped(self, message, *args, **kwargs):
    if self.isEnabledFor(SKIPPED_LEVEL):
        self._log(SKIPPED_LEVEL, message, args, **kwargs)
logging.Logger.skipped = _logger_skipped

logger = logging.getLogger()


def setup_logging(mode: str) -> None:
    """Configure logging: stdout + mode-specific file under logs/."""
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, "onboarding.log" if mode == "onboard" else "offboarding.log")

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter(LOG_FORMAT)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

class GoogleWorkspaceMockClient:
    """
    Mock client for Google Admin SDK.
    In production this would use service.users().insert() etc.
    """
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        mode_str = "[DRY RUN]" if dry_run else "[LIVE]"
        logger.info(f"Initialized Google Workspace Client in {mode_str} mode")

    def _simulate_api_call(self, action_name, user_email, success_rate=0.9):
        """Simulate API call with optional failure."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would execute: {action_name} for {user_email}")
            return True, "Skipped (Dry Run)"
        
        if random.random() > success_rate:
            error_msg = f"API Error: 500 Internal Server Error during {action_name}"
            logger.error(error_msg)
            return False, error_msg
        
        logger.info(f"[SUCCESS] Executed: {action_name} for {user_email}")
        return True, "Done"

    def create_user(self, user_data):
        first = str(user_data.get("firstName", "")).strip().lower()
        last = str(user_data.get("lastName", "")).strip().lower()
        email = f"{first}.{last}@swipey.com"
        return self._simulate_api_call("Create User", email)

    def delete_user(self, email):
        return self._simulate_api_call("Delete user", email)

    def add_to_group(self, email, group_name):
        return self._simulate_api_call(f"Add to Group '{group_name}'", email)

    def assign_license(self, email, license_type="Google Workspace Enterprise"):
        return self._simulate_api_call(f"Assign License '{license_type}'", email)

    def suspend_user(self, email):
        return self._simulate_api_call("Suspend User", email)

    def transfer_drive_files(self, from_email, to_email):
        return self._simulate_api_call(f"Transfer Drive files to {to_email}", from_email)

    def place_in_org_unit(self, email, org_unit_path):
        return self._simulate_api_call(f"Place in Org Unit '{org_unit_path}'", email)

    def force_sign_out(self, email):
        return self._simulate_api_call("Force sign out", email)

    def remove_licenses(self, email):
        return self._simulate_api_call("Remove licenses", email)

    def provision_slack(self, email):
        return self._simulate_api_call("Provision Slack access", email)

    def provision_clickup(self, email):
        return self._simulate_api_call("Provision ClickUp access", email)

    def provision_github(self, email):
        return self._simulate_api_call("Provision GitHub access", email)

    def remove_from_groups(self, email):
        return self._simulate_api_call("Remove from all groups", email)

    def unsuspend_user(self, email):
        return self._simulate_api_call("Unsuspend user", email)

    def restore_to_default_groups(self, email):
        return self._simulate_api_call("Restore to default groups", email)

    def reset_password(self, email):
        return self._simulate_api_call("Reset password", email)

    def configure_email_delegation(self, email, delegate_email):
        return self._simulate_api_call(f"Configure email delegation/forwarding to {delegate_email}", email)

    def set_gmail_auto_reply(self, email):
        return self._simulate_api_call("Set Gmail auto-reply", email)

    def archive_user_logs(self, email):
        return self._simulate_api_call("Archive user logs", email)

    def send_welcome_email(self, personal_email, work_email, temporary_password, first_name):
        """Send welcome email with temporary password to the new hire. Runs only when not in dry_run."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would send welcome email to {personal_email} (skipped)")
            return True, "Skipped (Dry Run)"
        logger.info(f"[SUCCESS] Sent welcome email to {personal_email} (work account {work_email}, temp password included)")
        return True, "Done"

    def send_manager_new_hire_notification(self, manager_email, new_hire_name, start_date, work_email):
        """Notify manager that a new employee starts today. Runs only when not in dry_run."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would send new hire notification to manager {manager_email} (skipped)")
            return True, "Skipped (Dry Run)"
        logger.info(f"[SUCCESS] Sent new hire notification to {manager_email}: {new_hire_name} starts {start_date} ({work_email})")
        return True, "Done"


# --- Validation ---
ONBOARDING_REQUIRED = (
    "firstName", "lastName", "personalEmail", "startDate", "department",
    "role", "managerEmail", "location", "needsSlack", "needsClickUp", "needsGitHub"
)
OFFBOARDING_REQUIRED = ("email", "lastDay", "reasonCode", "deviceReturnStatus", "transferToEmail")
EMAIL_RE = re.compile(r"^[^@]+@[^@]+\.[^@]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_onboarding_row(row: dict, row_index: int) -> tuple[bool, str | None]:
    """Return (True, None) if valid, else (False, error_message)."""
    for key in ONBOARDING_REQUIRED:
        if key not in row or not str(row[key]).strip():
            return False, f"Missing or empty required field: {key}"
    if not EMAIL_RE.match(str(row["personalEmail"]).strip()):
        return False, "Invalid personalEmail format"
    if not EMAIL_RE.match(str(row["managerEmail"]).strip()):
        return False, "Invalid managerEmail format"
    if not DATE_RE.match(str(row["startDate"]).strip()):
        return False, "Invalid startDate format (expected YYYY-MM-DD)"
    for key in ("needsSlack", "needsClickUp", "needsGitHub"):
        val = str(row[key]).strip().lower()
        if val not in ("true", "false", "yes", "no", "1", "0"):
            return False, f"Invalid {key} value (use true/false)"
    return True, None


def validate_offboarding_row(row: dict, row_index: int) -> tuple[bool, str | None]:
    """Return (True, None) if valid, else (False, error_message)."""
    for key in OFFBOARDING_REQUIRED:
        if key not in row or not str(row[key]).strip():
            return False, f"Missing or empty required field: {key}"
    if not EMAIL_RE.match(str(row["email"]).strip()):
        return False, "Invalid email format"
    if not EMAIL_RE.match(str(row["transferToEmail"]).strip()):
        return False, "Invalid transferToEmail format"
    if not DATE_RE.match(str(row["lastDay"]).strip()):
        return False, "Invalid lastDay format (expected YYYY-MM-DD)"
    return True, None


def generate_temporary_password(length: int = 16) -> str:
    """Generate a random temporary password for new users."""
    alphabet = string.ascii_letters + string.digits + "!@#$%"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def org_unit_from_row(row: dict) -> str:
    """Derive Org Unit path: /Department/{department}/Role/{role}."""
    dept = row["department"].strip().lower().replace(" ", "-")
    role = row["role"].strip().lower().replace(" ", "-")
    return f"/Department/{dept}/Role/{role}"


def parse_need_flag(value: str) -> bool:
    """Return True if value indicates need (true/yes/1), else False."""
    return str(value).strip().lower() in ("true", "yes", "1")


def result_row(email: str, status: str, reason: str, temporary_password: str | None = None) -> dict:
    """Build a result row dict for the results CSV. Include temporaryPassword only when provided (onboarding)."""
    row: dict = {"email": email, "status": status, "reason": reason}
    if temporary_password is not None:
        row["temporaryPassword"] = temporary_password
    return row


def run_step(
    client,
    email: str,
    done_steps: list,
    step_name: str,
    rollback_fn,
    step_callable,
) -> tuple[bool, str | None]:
    """
    Execute a step (callable returning (ok, msg)); on success append step_name to done_steps and return (True, None).
    On failure run rollback_fn(client, email, done_steps) and return (False, error_msg).
    """
    ok, msg = step_callable()
    if not ok:
        rollback_fn(client, email, done_steps)
        return False, msg
    done_steps.append(step_name)
    return True, None


def load_existing_results(filename: str) -> tuple[list[dict], set[str]]:
    """Load existing results from file. Returns (list of rows, set of emails with status Success)."""
    existing_rows = []
    success_emails = set()
    if not os.path.isfile(filename):
        return existing_rows, success_emails
    try:
        with open(filename, mode='r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                existing_rows.append(row)
                if row.get("status") == STATUS_SUCCESS:
                    success_emails.add(row.get("email", "").strip())
    except (csv.Error, OSError) as e:
        logger.warning(f"Could not load existing results from {filename}: {e}")
    return existing_rows, success_emails


def merge_results(
    existing_rows: list[dict], new_results: list[dict], key_field: str = "email"
) -> list[dict]:
    """Merge new results into existing by key_field. Skipped rows do not overwrite existing Success (so re-runs still skip)."""
    by_key = {row[key_field]: row for row in existing_rows}
    for row in new_results:
        if row.get("status") == STATUS_SKIPPED and row[key_field] in by_key:
            continue
        by_key[row[key_field]] = row
    return list(by_key.values())


def write_results(filename: str, data: list[dict]) -> None:
    """Write result rows to a CSV file. No-op if data is empty."""
    if not data:
        return
    keys = list(data[0].keys())
    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(data)
    logger.info(f"Results written to {filename}")


# --- Onboarding ---
def _rollback_onboarding_steps(client, email: str, done_steps: list) -> None:
    """Undo reversible onboarding steps in reverse order. Email/welcome steps are not rolled back."""
    if not done_steps:
        return
    logger.warning(f"Rolling back {len(done_steps)} step(s) for {email}")
    if STEP_ASSIGN_LICENSE in done_steps:
        client.remove_licenses(email)
    if STEP_ADD_TO_GROUPS in done_steps:
        client.remove_from_groups(email)
    if STEP_PLACE_IN_ORG_UNIT in done_steps:
        client.place_in_org_unit(email, "/")
    if STEP_CREATE_USER in done_steps:
        client.delete_user(email)


def process_one_onboarding_row(
    row: dict,
    row_index: int,
    client,
    onboarded_emails: set,
) -> dict:
    """Process a single onboarding CSV row. Returns a result row dict (email, status, reason, temporaryPassword)."""
    email = f"{row['firstName'].strip().lower()}.{row['lastName'].strip().lower()}@swipey.com"
    na = "N/A"

    if email in onboarded_emails:
        logger.skipped(f"User {email} already onboarded")
        return result_row(email, STATUS_SKIPPED, "Already onboarded", na)

    valid, err = validate_onboarding_row(row, row_index)
    if not valid:
        logger.warning(f"Row {row_index}: validation failed - {err}")
        return result_row(email, STATUS_FAILED, err, na)

    done_steps: list = []
    ou_path = org_unit_from_row(row)
    role_group = f"{row['role'].strip().lower().replace(' ', '-')}-team@swipey.com"

    def _add_both_groups():
        ok1, msg1 = client.add_to_group(email, role_group)
        if not ok1:
            return False, msg1
        ok2, msg2 = client.add_to_group(email, "all-hands@swipey.com")
        return (ok2, msg2)

    ok, msg = run_step(
        client, email, done_steps, STEP_CREATE_USER, _rollback_onboarding_steps, lambda: client.create_user(row)
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "", na)
    ok, msg = run_step(
        client, email, done_steps, STEP_PLACE_IN_ORG_UNIT, _rollback_onboarding_steps,
        lambda: client.place_in_org_unit(email, ou_path),
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "", na)
    ok, msg = run_step(
        client, email, done_steps, STEP_ADD_TO_GROUPS, _rollback_onboarding_steps, _add_both_groups
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "", na)
    ok, msg = run_step(
        client, email, done_steps, STEP_ASSIGN_LICENSE, _rollback_onboarding_steps, lambda: client.assign_license(email)
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "", na)

    if parse_need_flag(row.get("needsSlack", "")):
        ok, msg = client.provision_slack(email)
        if not ok:
            _rollback_onboarding_steps(client, email, done_steps)
            return result_row(email, STATUS_FAILED, msg or "", na)
    if parse_need_flag(row.get("needsClickUp", "")):
        ok, msg = client.provision_clickup(email)
        if not ok:
            _rollback_onboarding_steps(client, email, done_steps)
            return result_row(email, STATUS_FAILED, msg or "", na)
    if parse_need_flag(row.get("needsGitHub", "")):
        ok, msg = client.provision_github(email)
        if not ok:
            _rollback_onboarding_steps(client, email, done_steps)
            return result_row(email, STATUS_FAILED, msg or "", na)

    temp_password = "N/A (Dry Run)" if client.dry_run else generate_temporary_password()

    ok, msg = client.send_welcome_email(
        row["personalEmail"].strip(), email, temp_password, row["firstName"].strip()
    )
    if not ok:
        _rollback_onboarding_steps(client, email, done_steps)
        return result_row(email, STATUS_FAILED, msg or "", temp_password)
    ok, msg = client.send_manager_new_hire_notification(
        row["managerEmail"].strip(),
        f"{row['firstName'].strip()} {row['lastName'].strip()}",
        row["startDate"].strip(),
        email,
    )
    if not ok:
        _rollback_onboarding_steps(client, email, done_steps)
        return result_row(email, STATUS_FAILED, msg or "", temp_password)

    success_status = STATUS_DRY_RUN_SUCCESS if client.dry_run else STATUS_SUCCESS
    return result_row(email, success_status, "All steps completed", temp_password)


def process_onboarding(csv_file: str, client) -> None:
    """Run onboarding for all rows in the given CSV. Loads/merges results and writes onboarding_results.csv."""
    logger.info("Starting Onboarding Process...")
    try:
        existing_onboarding, onboarded_emails = load_existing_results("onboarding_results.csv")
        with open(csv_file, mode="r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            logger.warning("No rows to process in onboarding file.")
            return
        results = [
            process_one_onboarding_row(row, idx, client, onboarded_emails)
            for idx, row in enumerate(rows, start=2)
        ]
        if results:
            merged = merge_results(existing_onboarding, results)
            write_results("onboarding_results.csv", merged)
            succeeded = sum(1 for r in results if r["status"] in (STATUS_SUCCESS, STATUS_DRY_RUN_SUCCESS))
            skipped = sum(1 for r in results if r["status"] == STATUS_SKIPPED)
            failed = len(results) - succeeded - skipped
            logger.info(f"Onboarding finished: {succeeded} succeeded, {skipped} skipped, {failed} failed.")
    except FileNotFoundError:
        logger.error(f"File {csv_file} not found!")
        sys.exit(1)

# --- Offboarding ---
def _rollback_offboarding_steps(client, email: str, done_steps: list) -> None:
    """Undo reversible offboarding steps in reverse order. Drive transfer is never rolled back."""
    if not done_steps:
        return
    logger.warning(f"Rolling back {len(done_steps)} step(s) for {email}")
    if STEP_REMOVE_LICENSES in done_steps:
        client.assign_license(email)
    if STEP_REMOVE_FROM_GROUPS in done_steps:
        client.restore_to_default_groups(email)
    if STEP_SUSPEND in done_steps:
        client.unsuspend_user(email)


def process_one_offboarding_row(
    row: dict,
    row_index: int,
    client,
    offboarded_emails: set,
    require_approval: bool,
) -> dict:
    """Process a single offboarding CSV row. Returns a result row dict (email, status, reason)."""
    email = row.get("email", "").strip()

    if email in offboarded_emails:
        logger.skipped(f"User {email} already offboarded")
        return result_row(email, STATUS_SKIPPED, "Already offboarded")

    valid, err = validate_offboarding_row(row, row_index)
    if not valid:
        logger.warning(f"Row {row_index}: validation failed - {err}")
        return result_row(email or "unknown", STATUS_FAILED, err)

    if require_approval and not parse_need_flag(row.get("approved", "")):
        reason = "Manager approval required (approved column must be true/yes/1)"
        logger.warning(f"Row {row_index}: {reason}")
        return result_row(email, STATUS_FAILED, reason)

    transfer_to = row["transferToEmail"].strip()
    done_steps: list = []

    ok, msg = run_step(
        client, email, done_steps, STEP_SUSPEND, _rollback_offboarding_steps, lambda: client.suspend_user(email)
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "")
    ok, msg = run_step(
        client, email, done_steps, STEP_FORCE_SIGN_OUT, _rollback_offboarding_steps, lambda: client.force_sign_out(email)
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "")
    ok, msg = client.reset_password(email)
    if not ok:
        _rollback_offboarding_steps(client, email, done_steps)
        return result_row(email, STATUS_FAILED, msg or "")
    ok, msg = run_step(
        client, email, done_steps, STEP_REMOVE_FROM_GROUPS, _rollback_offboarding_steps,
        lambda: client.remove_from_groups(email),
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "")
    ok, msg = run_step(
        client, email, done_steps, STEP_REMOVE_LICENSES, _rollback_offboarding_steps, lambda: client.remove_licenses(email)
    )
    if not ok:
        return result_row(email, STATUS_FAILED, msg or "")

    ok, msg = client.transfer_drive_files(email, transfer_to)
    if not ok:
        _rollback_offboarding_steps(client, email, done_steps)
        return result_row(email, STATUS_FAILED, msg or "")
    ok, msg = client.configure_email_delegation(email, transfer_to)
    if not ok:
        _rollback_offboarding_steps(client, email, done_steps)
        return result_row(email, STATUS_FAILED, msg or "")
    ok, msg = client.set_gmail_auto_reply(email)
    if not ok:
        _rollback_offboarding_steps(client, email, done_steps)
        return result_row(email, STATUS_FAILED, msg or "")
    ok, msg = client.archive_user_logs(email)
    if not ok:
        _rollback_offboarding_steps(client, email, done_steps)
        return result_row(email, STATUS_FAILED, msg or "")

    success_status = STATUS_DRY_RUN_SUCCESS if client.dry_run else STATUS_SUCCESS
    return result_row(
        email,
        success_status,
        "Offboarding complete: suspended, signed out, password reset, removed from groups, licenses removed, Drive transferred, email delegation set, auto-reply set, logs archived",
    )


def process_offboarding(csv_file: str, client, require_approval: bool = True) -> None:
    """Run offboarding for all rows in the given CSV. Loads/merges results and writes offboarding_results.csv."""
    logger.info("Starting Offboarding Process...")
    try:
        existing_offboarding, offboarded_emails = load_existing_results("offboarding_results.csv")
        with open(csv_file, mode="r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            logger.warning("No rows to process in offboarding file.")
            return
        results = [
            process_one_offboarding_row(row, idx, client, offboarded_emails, require_approval)
            for idx, row in enumerate(rows, start=2)
        ]
        if results:
            merged = merge_results(existing_offboarding, results)
            write_results("offboarding_results.csv", merged)
            succeeded = sum(1 for r in results if r["status"] in (STATUS_SUCCESS, STATUS_DRY_RUN_SUCCESS))
            skipped = sum(1 for r in results if r["status"] == STATUS_SKIPPED)
            failed = len(results) - succeeded - skipped
            logger.info(f"Offboarding finished: {succeeded} succeeded, {skipped} skipped, {failed} failed.")
    except FileNotFoundError:
        logger.error(f"File {csv_file} not found!")
        sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Employee Lifecycle Automation")
    parser.add_argument('--mode', choices=['onboard', 'offboard'], required=True, help="Mode of operation")
    parser.add_argument('--file', required=True, help="Path to input CSV file")
    parser.add_argument('--dry-run', action='store_true', help="Simulate actions without changes")
    parser.add_argument('--no-require-approval', action='store_true', help="Offboard only: do not require approved column (process all rows)")

    args = parser.parse_args()
    setup_logging(args.mode)

    gw_client = GoogleWorkspaceMockClient(dry_run=args.dry_run)

    if args.mode == 'onboard':
        process_onboarding(args.file, gw_client)
    elif args.mode == 'offboard':
        process_offboarding(args.file, gw_client, require_approval=not args.no_require_approval)
