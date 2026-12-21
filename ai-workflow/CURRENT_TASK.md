# Proposed task: P11A1-REVIEW-001 (revision 1)

Status: BLOCKED — setup PR and explicit owner authorization pending.
Base inspected: 2d731828709cea9202e5287c3cbe6a6fb0481e2c (main at setup time). Rebase task start on approved main including protocol after checking intervening changes and documenting the actual base.
Owner: Darshan (agrawaldd-1). Implementer: Antigravity. Reviewer: ChatGPT.

## Objective
Establish evidence for a Phase 11A.1 pre-training audit and the reproducibility of the approved dataset bundle. No fitting, model training, execution of the Colab notebook, FYERS integration, or Phase 12 development.

## Scope
- Review commits 2b6eb1e, 0708349, 2d73182 and the corresponding code, manifests, configuration and notebook (static inspection only).
- Reconcile four dataset_v1.0.1 manifest identities, checksums, schema feature ordering, split counts and recorded leakage results. Check the actual local bundle and checksums offline if it is present; parquet and ZIP are ignored by Git. Never claim a missing check passed.
- Inspect pipeline and notebook for causal features, isolated test holdout, fold-only preprocessing, purging/embargo and calibration boundaries. Do not open/use holdout labels to select parameters; verify hashes only, without inspecting holdout contents. Identify any issue with empty-feature alignment from the latest fix without fitting any estimator.
- Flag stale README and ML_TRAINING_GUIDE (currently references dataset_v1.0.0), manifest git_commit b7543bd provenance and notebook selection via latest sorted spot_* path. Propose fixes rather than altering executable training code or data.
- Record local evidence, missing files, commands, outputs and limitations in IMPLEMENTATION_REPORT.md. No secret material or raw datasets in Git.

## Acceptance
- Report links to exact commit and files/line numbers, all four dataset IDs, and a pass/fail/not-run ledger for checks.
- Document unresolved data provenance and any risk of holdout leakage; distinguish reported checks from independent verification.
- No change to application code, training code, data, broker settings, or model status. Only the coordination report and PROJECT_STATUS.json may change for this task. Any documentation/code fix requires another owner-authorized task.
- All safety locks remain false; model status NOT_TRAINED (documented baseline, not independently verified local runtime). No automatic training even if reviewers recommend readiness.
- Push an implementation PR and wait for independent review and human merge. Do not proceed to Phase 11B/12.
