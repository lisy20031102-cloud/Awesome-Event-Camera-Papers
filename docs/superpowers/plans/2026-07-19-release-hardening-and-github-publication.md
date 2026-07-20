# Release Hardening and GitHub Publication Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Verify the bounded 45-paper release candidate, fix only demonstrated release blockers, package it, and publish it to a reviewable GitHub branch without replacing remote history.

**Architecture:** Treat the exported directory as the local validation source of truth and use a project-local virtual environment for reproducibility. After every release gate passes, materialize the tracked tree as a commit whose parent is the remote `main` placeholder commit, then create a draft pull request through the authenticated GitHub connector.

**Tech Stack:** Python 3.13, pytest, Ruff, mypy, setuptools/wheel, Git, PowerShell, GitHub Git Data API connector.

---

## File Responsibility Map

- `CHANGELOG.md`: release scope, implemented safety fixes, and bounded-data limitation.
- `docs/UPLOAD_TO_GITHUB.md`: exact initial-import and Actions enablement procedure.
- `docs/superpowers/specs/2026-07-19-release-hardening-and-github-publication-design.md`: approved design and release constraints.
- `docs/superpowers/plans/2026-07-19-release-hardening-and-github-publication.md`: executable release plan and checklist.
- `README.md`, `README.zh-CN.md`: generated public artifacts; they must not be edited manually.
- `dist/Awesome-Event-Camera-Papers-v0.1.0.zip`: ignored, reproducible release archive built from the validated Git tree.
- `tests/`: regression coverage if and only if verification exposes a product defect.
- `src/event_camera_papers/`: minimal production fixes if and only if a failing regression test demonstrates the need.

### Task 1: Create the isolated verification environment

**Files:**
- Create (ignored): `.venv/`
- Verify: `pyproject.toml`

- [ ] **Step 1: Confirm the interpreter satisfies the package requirement**

Run:

```powershell
python --version
python -c "import sys; assert sys.version_info >= (3, 12); print(sys.executable)"
```

Expected: Python reports version 3.12 or newer and the assertion exits 0.

- [ ] **Step 2: Create the project-local virtual environment**

Run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip --version
```

Expected: both commands exit 0 and pip resolves inside `.venv`.

- [ ] **Step 3: Install the package and development dependencies**

Run:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Expected: installation exits 0 and installs `event-camera-papers`, pytest, Ruff, and mypy.

- [ ] **Step 4: Confirm the CLI and quality tools resolve from the environment**

Run:

```powershell
.\.venv\Scripts\event-papers.exe --help
.\.venv\Scripts\ruff.exe --version
.\.venv\Scripts\mypy.exe --version
.\.venv\Scripts\pytest.exe --version
```

Expected: every command exits 0.

### Task 2: Run the complete baseline verification gate

**Files:**
- Verify: `src/`
- Verify: `tests/`
- Verify: `scripts/`
- Verify: `data/papers.yml`
- Verify: `data/review_queue.yml`
- Verify: `README.md`
- Verify: `README.zh-CN.md`

- [ ] **Step 1: Record the generated README baseline**

Run:

```powershell
Get-FileHash -Algorithm SHA256 README.md,README.zh-CN.md
```

Expected: two SHA-256 hashes are printed for comparison after rendering.

- [ ] **Step 2: Run formatting, lint, and strict type checks**

Run:

```powershell
.\.venv\Scripts\ruff.exe format --check src tests scripts
.\.venv\Scripts\ruff.exe check src tests scripts
.\.venv\Scripts\mypy.exe src
```

Expected: every command exits 0 with no formatting, lint, or type errors.

- [ ] **Step 3: Run the full test suite**

Run:

```powershell
.\.venv\Scripts\pytest.exe -q
```

Expected: all collected tests pass; only explicitly documented integration skips are allowed.

- [ ] **Step 4: Run the clean-wheel render and validate smoke test**

Run:

```powershell
.\.venv\Scripts\pytest.exe tests/integration/test_wheel.py -q
```

Expected: the isolated wheel environment renders both READMEs and validates the copied catalog successfully.

- [ ] **Step 5: Validate and deterministically render the catalog**

Run:

```powershell
.\.venv\Scripts\event-papers.exe validate
.\.venv\Scripts\event-papers.exe render
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' diff --exit-code -- README.md README.zh-CN.md
```

Expected: validation and rendering exit 0 and Git reports no README diff.

- [ ] **Step 6: Run the Makefile-equivalent aggregate gate**

Run:

```powershell
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m ruff format --check src tests
.\.venv\Scripts\python.exe -m mypy src
.\.venv\Scripts\python.exe -m pytest --cov=event_camera_papers --cov-report=term-missing
.\.venv\Scripts\python.exe -m event_camera_papers.cli validate
.\.venv\Scripts\python.exe -m event_camera_papers.cli render
```

Expected: every command exits 0, coverage is at least the configured 85%, and rendering remains clean. This is the portable Windows equivalent of `make check` when GNU Make is unavailable.

### Task 3: Handle any demonstrated release blocker

**Files:**
- Test: the smallest relevant file under `tests/unit/` or `tests/integration/`
- Modify: only the directly responsible file under `src/event_camera_papers/`, `scripts/`, or configuration

- [ ] **Step 1: Stop on the first failing gate and preserve its complete output**

Do not change production code. Re-run only the failing command with verbose output and identify whether the failure is a product defect, a deterministic generated-artifact difference, or an environmental/network failure.

- [ ] **Step 2: Apply systematic debugging before proposing a fix**

Trace the failing value or behavior to its origin, compare it with a working adjacent implementation, and state one falsifiable root-cause hypothesis. Test the hypothesis with the smallest read-only or diagnostic command.

- [ ] **Step 3: For a product defect, create one focused failing regression test**

Run the exact new test alone and confirm it fails for the demonstrated defect rather than a syntax, fixture, or import error. Do not edit production code until this RED result exists.

- [ ] **Step 4: Implement the minimum fix and prove GREEN**

Modify only the responsible production unit, run the focused regression test until it passes, then run its containing test file. Do not bundle unrelated cleanup.

- [ ] **Step 5: Return to Task 2 from the beginning**

Expected: the entire gate, not only the focused test, must pass before release metadata or GitHub state is changed.

If Task 2 has no failures, mark Task 3 not needed and continue.

### Task 4: Finalize release documentation

**Files:**
- Modify: `CHANGELOG.md`
- Modify: `docs/UPLOAD_TO_GITHUB.md`

- [ ] **Step 1: Add the final release safety fixes to the changelog**

Under `## [0.1.0] - 2026-07-17`, after the existing `### Added` list, add:

```markdown
### Fixed

- Hardened monthly report paths against absolute paths, traversal, symlink
  parents and targets, non-Markdown outputs, and writes outside the monthly
  report directory.
- Made ECVA year detection fail closed when a page has no verifiable year
  section or per-paper year marker.
- Prevented authenticated, hooked, or custom-header HTTP requests from using
  the URL-only response cache.
- Preserved existing canonical papers when incoming stable identifiers
  collide, routing conflicts to the review queue instead of overwriting data.
```

- [ ] **Step 2: Clarify the bounded initial-release scope in the upload guide**

After the first paragraph of `docs/UPLOAD_TO_GITHUB.md`, add:

```markdown
## 当前发布范围

`v0.1.0` 是经过验证的初始版本，规范数据包含 45 篇逐条审核的
CVPR 2024–2026 bounded seed。它不是完整的跨会议、跨期刊回填；后续数据只能
通过官方会议页面或合格出版社证据进入公开列表，发现来源不能单独提升论文。
```

- [ ] **Step 3: Review documentation claims**

Run:

```powershell
rg -n "45|bounded|cross-venue|跨会议|v0\.1\.0" CHANGELOG.md docs/UPLOAD_TO_GITHUB.md README.md README.zh-CN.md
```

Expected: the release notes and upload guide clearly state the 45-paper bounded scope and do not claim exhaustive venue coverage.

### Task 5: Re-run the release gate after documentation changes

**Files:**
- Verify: entire tracked project tree

- [ ] **Step 1: Re-run all Task 2 commands**

Expected: every formatting, lint, type, test, wheel, validation, rendering, and coverage command exits 0 with fresh output.

- [ ] **Step 2: Inspect the complete local diff**

Run:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' status --short
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' diff --check
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' diff
```

Expected: only intentional source/tests, `CHANGELOG.md`, upload guidance, and plan/spec changes appear; `git diff --check` exits 0.

- [ ] **Step 3: Commit only verified release changes**

Run:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' add CHANGELOG.md docs tests src scripts config data README.md README.zh-CN.md
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' commit -m "release: harden initial paper catalog"
```

Expected: one intentional release-hardening commit. If no product files changed, the commit contains only release documentation and plan updates.

### Task 6: Build and verify the release archive

**Files:**
- Create (ignored): `dist/Awesome-Event-Camera-Papers-v0.1.0.zip`

- [ ] **Step 1: Create the archive from the verified Git tree**

Run:

```powershell
New-Item -ItemType Directory -Force -Path dist | Out-Null
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' archive --format=zip --prefix=Awesome-Event-Camera-Papers/ -o dist/Awesome-Event-Camera-Papers-v0.1.0.zip HEAD
```

Expected: the archive command exits 0. Because it archives tracked files only, `.git`, `.venv`, caches, and other ignored artifacts are absent.

- [ ] **Step 2: Verify archive structure and required files**

Run:

```powershell
.\.venv\Scripts\python.exe -m zipfile -l dist/Awesome-Event-Camera-Papers-v0.1.0.zip
```

Expected: every entry begins with `Awesome-Event-Camera-Papers/`; the listing includes all three `.github/workflows/*.yml` files and does not include `.git/`, `.venv/`, cache directories, or another nested project root.

- [ ] **Step 3: Compute the release checksum**

Run:

```powershell
Get-FileHash -Algorithm SHA256 dist/Awesome-Event-Camera-Papers-v0.1.0.zip
```

Expected: one SHA-256 value is recorded for the final handoff.

### Task 7: Publish the validated tree to GitHub

**Files:**
- Publish: every tracked file returned by `git ls-files`
- Target repository: `lisy20031102-cloud/Awesome-Event-Camera-Papers`
- Target branch: `agent/release-hardening`
- Base branch: `main`

- [ ] **Step 1: Reconfirm repository metadata and write permission**

Use the GitHub connector to fetch repository metadata and confirm the default branch is `main`, the repository is not archived, and `permissions.push` is true.

- [ ] **Step 2: Inspect the remote base commit and branch namespace**

Use GitHub commit search with an empty query scoped to the repository to obtain the latest `main` commit and fetch its tree metadata. Search branches for `agent/release-hardening`. If that branch already exists, do not overwrite it; use `agent/release-hardening-20260719` instead.

- [ ] **Step 3: Upload tracked files as Git blobs**

Run locally:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' ls-files
```

For each returned path, read the exact bytes, base64-encode them, and call `github_create_blob` with `encoding: "base64"`. Process blobs in bounded batches and retain the returned SHA for every path.

- [ ] **Step 4: Create the Git tree and commit**

Call `github_create_tree` with the remote `main` tree as `base_tree_sha`. Build one
element per local tracked file from the path-to-blob-SHA mapping produced in the
previous step:

```javascript
const treeElements = blobs.map(({ path, sha }) => ({
  path,
  mode: "100644",
  type: "blob",
  sha,
}));
```

Call `github_create_commit` with message `release: publish verified initial paper catalog`, the new tree SHA, and the current remote `main` commit as the single parent.

- [ ] **Step 5: Create the publication branch without force**

Call `github_create_branch` using the new commit SHA. Do not call a forced ref update and do not alter `main`.

- [ ] **Step 6: Open a draft pull request**

Create a draft PR targeting `main` with title `release: publish verified initial paper catalog`. The body must state:

```markdown
## Summary

- publish the complete event-camera and visual-SNN curation pipeline
- include the audited 45-paper CVPR 2024–2026 bounded seed
- add bilingual generated Awesome lists and monthly PR automation
- document that cross-venue backfill remains future work

## Validation

- Ruff format and lint
- strict mypy
- full pytest suite and coverage gate
- clean-wheel render/validate smoke test
- deterministic README render and catalog validation
- release archive structure and SHA-256 verification

## Safety

This PR does not auto-merge and does not claim exhaustive cross-venue coverage.
```

- [ ] **Step 7: Verify the remote result**

Fetch `README.md`, `pyproject.toml`, `.github/workflows/ci.yml`, and the new design/plan from the publication branch. Confirm their blob contents match the local files, then fetch the draft PR and record its URL, head branch, base branch, and commit SHA.

### Task 8: Final handoff

**Files:**
- Verify: local Git state
- Verify: release archive
- Verify: GitHub draft PR

- [ ] **Step 1: Run final local status checks**

Run:

```powershell
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' status --short --branch
& 'C:\Program Files\Git\cmd\git.exe' -c 'safe.directory=C:/Users/20159/Desktop/Awesome-Event-Camera-Papers' log --oneline --decorate --max-count=5
Get-FileHash -Algorithm SHA256 dist/Awesome-Event-Camera-Papers-v0.1.0.zip
```

Expected: tracked worktree is clean, commits are intentional, and the checksum matches Task 6.

- [ ] **Step 2: Report exact evidence**

Report test counts, coverage, lint/type results, archive path and SHA-256, publication branch, commit SHA, and draft PR URL. State the bounded 45-paper limitation and leave merge approval to the user.
