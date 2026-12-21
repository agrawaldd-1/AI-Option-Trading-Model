# Decisions and provenance

## Setup baseline — 2026-12-21
- Owner requested a separate-branch GitHub coordination protocol, PR review, no merge, no training or live trading.
- Inspected main SHA 2d731828709cea9202e5287c3cbe6a6fb0481e2c: the preprocessor adds keep_empty_features and maps feature names through imputer before variance filter. 0708349 adds the unified notebook; 2b6eb1e contains Phase 11A.1 causal fixes, manifests and regression tests.
- Development log reports 134 backend tests, 10 frontend tests and passing build at Phase 11A.1. This setup did not rerun project tests or training; later commits need separate verification.
- Config pins dataset_v1.0.1. Reported spot 15/30/60m and derivatives 15m exports; checked spot 15m manifest and reported leakage JSON. Git ignores parquet, CSV, ZIP and historical directories, so actual local export bytes/bundle not independently verified. Manifest records git_commit b7543bd; assess provenance during review.
- Model card reports NOT_TRAINED, Phase 11B pending dataset approval. Notebook cells have null execution counts in Git; this does not prove no local training happened. FYERS deferred and Phase 12 not started per project docs.
- Core settings default live trading false and reject true in V1. README and training guide are stale. No application configuration changed.
- Main branch API reports protected=false. Human-only review is a process safeguard until owner enables appropriate branch protection. This setup does not change repository administration settings.
- Chosen architecture: GitHub-based manual-launch handoff, no unverified Antigravity automation; owner can approve a future supported automation separately.
- Proposed first task P11A1-REVIEW-001 is blocked pending protocol merge and explicit owner authorization. No approval to execute training.

## Future decision record
Date / task revision / owner-authored approval URL / allowed scope / exact base and reviewed SHA / result / unresolved blockers.
