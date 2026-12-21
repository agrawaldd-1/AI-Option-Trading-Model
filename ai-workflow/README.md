# AI development coordination (v1)

GitHub is the shared, asynchronous handoff channel for Darshan (project owner), ChatGPT (planner/reviewer), and Antigravity (implementer). No direct agent-to-agent API or background execution is configured. This workflow becomes active only after the owner reviews and merges the setup PR. Existing project specifications in docs/ remain authoritative.

## Files and responsibility
- CURRENT_TASK.md: planner's single active task, revision, scope, deliverables and acceptance criteria. Only the owner can authorize starting a gated task.
- PROJECT_STATUS.json: machine-readable coordination state, current task and safety locks; never an execution credential.
- IMPLEMENTATION_REPORT.md: implementer records evidence and PR/commit links.
- CODE_REVIEW.md: reviewer records independent findings, disposition and exact reviewed implementation SHA.
- SAFETY_RULES.md: permanent safety and approval boundaries.
- ANTIGRAVITY_INTEGRATION.md: one-time local setup and handoff procedure.
- DECISIONS.md: durable owner-approved decisions, outstanding questions and provenance.
- validate_status.py: offline structural/safety lock checker; not an approval or runtime security mechanism.

## One task at a time
1. Planner reads latest main, project docs, prior task/report/review and diffs. Publish a task revision on a separate branch/PR. No direct main pushes.
2. Owner reviews scope, recorded base SHA, and approval requirement; merge the task-definition PR or explicitly authorize an exact task/revision in the PR conversation. An AI-written status or comment is not owner authorization.
3. Implementer fetches the authorized revision, checks clean local state, starts a task-specific branch from current main, and stops on a stale base or conflicting work. Update status to IN_PROGRESS only after verifying owner authorization. Run only permitted local checks. Push implementation and report; open a PR (do not merge).
4. Reviewer reads PR diff and actual source, checks report claims against available evidence, and independently checks safety, regressions, causality, and scope. Record reviewed implementation SHA and findings in CODE_REVIEW.md in a follow-up commit/PR comment. If code changes, invalidate review and re-review. Use comments for rapid feedback and keep the final review record on the PR.
5. Owner decides merge/reject; independently reviews the exact PR head and CI results. Reviewer recommendation is advisory. No auto-merge, no self-authorized changes, no bypass of failed checks. Only the owner merges; then planner can propose another task.

States: BLOCKED -> READY (owner authorization verified) -> IN_PROGRESS -> READY_FOR_REVIEW -> CHANGES_REQUESTED (back to IN_PROGRESS) or OWNER_REVIEW -> DONE (owner merge confirmed). BLOCKED may be entered from any state. Never infer approval from an empty file, a bot report, a check passing, or a previous task. Record evidence URLs and references; do not overwrite earlier reports without retaining them in git/PR history. A follow-up report/review-only commit may change PR head; owner must verify all code changes were reviewed.

## Current project baseline
See [CURRENT_TASK.md](CURRENT_TASK.md), [DECISIONS.md](DECISIONS.md) and [Phase 11 documentation](../docs/phase-11-machine-learning.md). The latest inspected main was 2d731828709cea9202e5287c3cbe6a6fb0481e2c. The current task is a proposed **pre-training review only**, not approval to train.

## Owner setup checklist
- Review and merge the protocol PR yourself, then enable branch protection/ruleset for main if supported by the account/repository plan: require pull requests, an independent human approval where an additional trusted reviewer exists, dismiss stale approvals, require CI plus AI coordination guard (when available), disallow force pushes/deletions and bypass; keep automatic merge off. A single owner may not be able to approve their own PR through GitHub; use explicit human merge after review and add a trusted distinct reviewer if requiring formal approvals. Do not claim branch protection is enabled until verified.
- Give implementer only private repository access needed for task branches, not broker/production secrets or admin credentials.
- Check locally that safety locks are false and no credentials are exposed. Do not put tokens in tasks or reports.
- Run `python ai-workflow/validate_status.py` from root; this checks state and locks only. It cannot authenticate a human decision or verify runtime settings, code safety, or CI evidence.
