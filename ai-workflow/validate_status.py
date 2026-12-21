"""Offline protocol metadata validation; does not authenticate approvals."""
import json
import re
import sys
from pathlib import Path

STATES = {"BLOCKED", "READY", "IN_PROGRESS", "READY_FOR_REVIEW", "CHANGES_REQUESTED", "OWNER_REVIEW", "DONE"}
FALSE_FLAGS = ("LIVE_TRADING_ENABLED", "execution_authorized", "training_authorized", "phase12_authorized", "auto_merge")
SHA = re.compile(r"[0-9a-f]{40}")
TASK = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)+")
PR = re.compile(r"https://github\.com/agrawaldd-1/AI-Option-Trading-Model/pull/[1-9][0-9]*(?:#[A-Za-z0-9_-]+)?")

def validate(s):
    errors = []
    if not isinstance(s, dict):
        return ["status must be a JSON object"]
    def require(ok, message):
        if not ok:
            errors.append(message)
    def match(pattern, value):
        return isinstance(value, str) and pattern.fullmatch(value) is not None
    require(s.get("protocol_version") == "1.0", "unsupported protocol version")
    require(match(TASK, s.get("task_id")), "invalid task id")
    require(type(s.get("task_revision")) is int and s["task_revision"] > 0, "invalid task revision")
    state = s.get("state")
    require(isinstance(state, str) and state in STATES, "unknown state")
    require(match(SHA, s.get("inspected_base_sha")), "missing inspected base SHA")
    for flag in FALSE_FLAGS:
        require(s.get(flag) is False, f"{flag} must be false")
    require(s.get("fyers_deferred") is True, "FYERS must remain deferred")
    require(s.get("phase") == "11A.1", "phase must stay 11A.1 until separate owner-approved protocol revision")
    require(s.get("dataset_version") == "dataset_v1.0.1", "dataset version changed")
    require(s.get("model_status") == "NOT_TRAINED", "model status must remain NOT_TRAINED")
    if state == "BLOCKED":
        require(isinstance(s.get("blocker"), str) and bool(s["blocker"].strip()), "blocked tasks require a reason")
    if isinstance(state, str) and state in STATES - {"BLOCKED"}:
        require(match(PR, s.get("owner_task_authorization_url")), "missing owner authorization reference (must be verified manually)")
    if state in ("IN_PROGRESS", "READY_FOR_REVIEW", "CHANGES_REQUESTED", "OWNER_REVIEW", "DONE"):
        require(match(SHA, s.get("task_base_sha")), "missing actual task base SHA")
    if state in ("READY_FOR_REVIEW", "CHANGES_REQUESTED", "OWNER_REVIEW", "DONE"):
        require(match(SHA, s.get("implementation_sha")), "missing implementation SHA")
        require(match(PR, s.get("implementation_pr_url")), "missing implementation PR URL")
    if state in ("OWNER_REVIEW", "DONE"):
        require(match(SHA, s.get("reviewed_implementation_sha")) and s.get("reviewed_implementation_sha") == s.get("implementation_sha"), "review SHA missing or stale")
    if state == "DONE":
        require(match(PR, s.get("owner_merge_url")), "missing human merge reference (must be verified manually)")
    return errors

def main():
    try:
        s = json.loads(Path(__file__).with_name("PROJECT_STATUS.json").read_text(encoding="utf-8"))
        errors = validate(s)
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Coordination status checks passed (metadata only; no approval implied).")
    return 0

if __name__ == "__main__":
    sys.exit(main())
