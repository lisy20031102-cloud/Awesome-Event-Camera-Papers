# Release Hardening and GitHub Publication Design

Date: 2026-07-19  
Target repository: `lisy20031102-cloud/Awesome-Event-Camera-Papers`

## Purpose

Turn the current 45-paper bounded CVPR release candidate into a verified,
reviewable initial GitHub release without expanding the catalog to a full
cross-venue backfill.

## Scope

- Preserve the audited 45-paper canonical dataset and its two independent
  catalog memberships.
- Run the complete local quality and release verification suite on Windows.
- Fix only issues that block the release or make its published claims
  inaccurate.
- Update release notes and upload guidance to reflect the final verified state.
- Publish the complete repository to a new branch based on the remote `main`
  branch and open a draft pull request.
- Produce a clean release archive as a fallback when direct GitHub publication
  is unavailable.

## Non-goals

- No 2024-2026 cross-venue backfill beyond the existing bounded CVPR seed.
- No weakening of official/publisher evidence requirements.
- No automatic merge, direct replacement of remote history, or force push.
- No unrelated refactoring or new product features.

## Current State

The local directory is an exported project tree without `.git` history. The
remote repository is public, uses `main` as its default branch, and currently
contains only a placeholder `README.md`. The GitHub connector reports write
permission. Local Git is installed, Python 3.13 satisfies the declared
`Python >=3.12` requirement, and GitHub CLI is not installed. Direct Git HTTPS
access is unreliable, so publication must support the GitHub API connector as
the primary safe fallback.

## Release Workflow

### 1. Establish a reproducible environment

Create a project-local virtual environment with Python 3.13 and install the
package with its development dependencies. Do not depend on global Python
packages.

### 2. Verify before changing behavior

Run formatting, linting, strict type checking, the full test suite, the wheel
integration test, catalog validation, README rendering, and deterministic
artifact checks. Capture exact failures and distinguish product defects from
missing local tools or external network failures.

### 3. Repair release blockers only

For any product defect, first reproduce it with a focused failing test, then
make the smallest production change that passes that test. Re-run the focused
test and the affected suite before returning to the complete verification
gate. Environmental failures are documented and handled without changing
catalog acceptance rules.

### 4. Finalize release metadata

Update `CHANGELOG.md` and `docs/UPLOAD_TO_GITHUB.md` so they describe the
bounded 45-paper initial release, current safety fixes, verification commands,
and the non-exhaustive nature of the dataset. Do not claim a full cross-venue
backfill.

### 5. Publish without overwriting history

Create `agent/release-hardening` from remote `main`. Upload the validated
project tree to that branch while retaining the remote placeholder commit as
its parent. Open a draft pull request targeting `main` with a summary of the
scope, limitations, and verification evidence. Do not merge the pull request
automatically.

If command-line Git access remains unavailable, use the authenticated GitHub
connector's Git data operations to create blobs, a tree, a commit, and the
branch ref. This preserves the same branch-and-PR model. Browser upload is only
the final fallback.

### 6. Prepare a release archive

Build a ZIP with exactly one top-level `Awesome-Event-Camera-Papers/`
directory. Include `.github/workflows` and exclude `.git`, virtual
environments, caches, coverage output, `uv.lock`, `.superpowers`, and build
artifacts. Verify the archive layout and compute SHA-256.

## Error Handling

- A failed check blocks publication until its root cause is understood.
- A source-network failure is reported as environmental evidence and never
  causes unverified papers to be promoted.
- A README render that changes tracked output unexpectedly is treated as a
  release blocker.
- A remote branch-name collision is resolved by inspecting the existing branch;
  it is never overwritten blindly.
- Any GitHub write failure leaves the validated local tree and release archive
  intact for retry or browser upload.

## Verification Gates

The release branch may be published only after the applicable commands exit
successfully:

```powershell
ruff format --check src tests scripts
ruff check src tests scripts
mypy src
pytest -q
pytest tests/integration/test_wheel.py -q
event-papers validate
event-papers render
```

The generated READMEs must remain deterministic after rendering. The final
repository status must contain only intentional release changes. The release
archive must pass structural inspection and checksum generation.

## Acceptance Criteria

- All locally reproducible release checks pass with fresh evidence.
- The public data remains the audited 45-paper bounded CVPR seed.
- Documentation clearly states that cross-venue backfill is incomplete.
- The GitHub branch contains the complete validated project, including hidden
  workflows, without nested project directories or local artifacts.
- A draft pull request targets `main` and contains validation evidence.
- No remote history is force-pushed, replaced, or automatically merged.
