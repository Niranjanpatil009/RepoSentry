# RepoSentry – Company Interview Preparation Guide

---

## A. 60-Second Project Introduction

> "RepoSentry is a full-stack Python and Django web application I built to evaluate the engineering health of public GitHub repositories. Instead of relying on paid AI APIs or cloning untrusted code locally, a user submits any public GitHub repository URL, and RepoSentry queries the official GitHub REST API to inspect repository metadata, directory structure, README completeness, dependency manifests, and commit activity.
>
> Behind the scenes, I architected a modular rule-based analysis pipeline—separate analyzers for README, project structure, dependencies, and activity—feeding into a transparent 100-point scoring engine and a priority-ranked recommendation generator. It avoids penalizing projects for conventions that don't apply to their stack—like checking a static HTML/CSS site for `package.json`—and persists reports in SQLite so users can search, revisit, re-analyze, or delete past evaluations."

---

## B. Three-Minute Technical Explanation

1. **Problem & Architectural Goal**: Reviewing a repository manually means checking README sections, `.gitignore`, licenses, dependency files, tests, CI workflows, and commit recency across multiple GitHub tabs. I wanted a fast, deterministic, zero-cost tool that audits these signals safely without executing untrusted code.
2. **Input Validation & Bounded API Client (`github_api.py`)**: Before making any network call, `parse_github_url` strictly validates the URL scheme, ensures the host is `github.com`, rejects userinfo spoofing (`user@github.com`), custom ports, queries, and extra path segments, and validates owner/repo regexes. The client uses `requests.Session` with `(5, 10)` second connect/read timeouts, bounded pagination, and explicit exception classes for 404, 403/429 rate limits (reading `X-RateLimit-Reset`), timeouts, and malformed JSON. It limits inspection to metadata, root contents, 10 commits, 30 contributors, 1 recursive tree call, README (512 KB cap), and up to 4 dependency manifests (256 KB cap each).
3. **Modular Analysis Engine (`analyzer.py` + 4 specialized analyzers)**:
   - `readme_analyzer.py` parses Markdown ATX/Setext, reStructuredText, and HTML headings, estimates word count, checks 7 key sections, and safely skips binary/empty/oversized files.
   - `structure_analyzer.py` merges root contents and the recursive tree to classify `Python`, `JavaScript`, `Java`, `HTML/CSS`, `C/C++`, `Mixed`, or `Other`, applying technology-aware checks.
   - `dependency_analyzer.py` safely parses `requirements.txt`, `pyproject.toml` (using Python 3.12's `tomllib`), `Pipfile`, `package.json`, `pom.xml` (blocking `DOCTYPE`/`ENTITY` XML attacks), and `build.gradle`.
   - `activity_analyzer.py` distinguishes missing API data from `0` commits and separates metadata `updated_at` changes from actual code pushes (`pushed_at`/commits).
4. **Transparent Scoring & Recommendations (`scoring.py`, `recommendations.py`)**: Six weighted categories sum to 100 points (`README Quality 20`, `Project Structure 20`, `Dependency Management 15`, `Repository Activity 15`, `Documentation & Configuration 15`, `Development Practices 15`), classifying repositories into `Excellent`, `Good`, `Needs Improvement`, or `Poor`. Unavailable API metrics receive neutral baselines and are surfaced separately instead of unfairly zeroing out scores. `recommendations.py` maps real gaps into `High`/`Medium`/`Low` suggestions explaining *why* each matters.
5. **Persistence, Security & Testing**: Reports use the Post/Redirect/Get pattern, serialize `datetime` fields into JSON for SQLite (`RepositoryAnalysis`), prevent duplicates via `canonical_slug`, escape all untrusted GitHub strings via Django templates, enforce CSRF, and are backed by 40 automated mocked unit/integration tests.

---

## C. Technologies Used & Why

- **Python 3.12**: Strong standard library (`urllib.parse`, `tomllib`, `xml.etree.ElementTree`, `json`, `base64`, `re`, `unittest.mock`) enabled building multi-format parsers without bloated third-party dependencies.
- **Django 5.2**: Provides clean MTV separation, ORM migrations, CSRF protection, template auto-escaping against XSS, message framework, and a built-in test runner.
- **SQLite**: Zero-configuration relational storage ideal for single-node local persistence of `RepositoryAnalysis` records with native `JSONField` support.
- **GitHub REST API (`requests`)**: Official, unauthenticated-friendly JSON API for inspecting public repositories without cloning gigabytes of history or executing untrusted files.
- **HTML5 & CSS3**: Semantic markup and custom CSS variables for the dark-navy/light-surface developer SaaS aesthetic and pure-SVG circular score gauge.
- **Bootstrap 5.3**: Responsive grid layout, accessible confirmation modals, badges, progress bars, and consistent spacing across desktop and mobile.
- **Vanilla JavaScript**: Lightweight DOM interactions (`main.js`) for quick-fill example buttons, form loading spinners, `pageshow` bfcache reset, and safe `textContent` modal binding without frontend framework overhead.

---

## D. Core System Explanations

- **How the GitHub API works in RepoSentry**: `github_api.py` constructs whitelisted `https://api.github.com/repos/{owner}/{repo}...` URLs only after `parse_github_url` validates `(owner, repo)`. It uses a shared `requests.Session` per analysis with `(5, 10)` second timeouts and official version headers (`2022-11-28`).
- **How repository analysis is performed**: `analyzer.py` calls `fetch_repository_overview` (failing fast if the repo doesn't exist or core API is rate-limited) and wraps optional sub-fetches (`tree`, `readme`, manifests) in `try/except GitHubAPIError` so partial failures attach warnings instead of crashing the whole report.
- **How the health score is calculated**: `scoring.py` evaluates 6 weighted categories from observed evidence, applies technology-aware rules (e.g., static HTML/CSS sites aren't penalized for missing `package.json` or unit tests), and records explicit `+` awarded and `-` deducted reasons.
- **How recommendations are generated**: `recommendations.py` inspects the structured outputs from all analyzers, creates deduplicated action items with `High`/`Medium`/`Low` priorities and *"Why it matters"* explanations, and sorts them deterministically.
- **How analysis history is stored**: `RepositoryAnalysis.save_from_report` trims bulky raw `tree['items']`, converts `datetime` objects to ISO strings (`serialize_report_for_storage`), and runs `update_or_create` on `canonical_slug` (`owner/repo` lowercased) so re-analyzing updates the single record in SQLite. Reopening `/report/<pk>/` runs `deserialize_report_from_storage` to restore `datetime` objects for template rendering.
- **How Django handles requests and responses**: `reposentry/urls.py` delegates to `analyzer/urls.py`. `POST /` validates CSRF, runs analysis, persists to SQLite, and returns a `302` redirect (PRG) to `GET /report/<pk>/`, which renders `report.html`. `/history/` queries `RepositoryAnalysis` via Django ORM, and `/history/<pk>/delete/` confirms and removes records via `POST`.

---

## E. 16 Likely Technical Interview Questions & Answers

1. **Why didn't you clone the GitHub repository locally using `git clone`?**  
   Cloning downloads entire commit histories (hundreds of MBs for repos like `django/django`), consumes disk/bandwidth, and increases risk when handling untrusted files. Using the GitHub REST API fetches only metadata, the file tree, README, and specific manifest files in seconds.

2. **How do you prevent SSRF or URL manipulation when users submit arbitrary URLs?**  
   `parse_github_url` uses `urlsplit`, enforces `http`/`https`, restricts the hostname strictly to `github.com` or `www.github.com`, rejects `username@host` credentials, custom ports, queries, and fragments, requires exactly two path segments, and validates `owner` and `repo` against strict allowlist regexes before interpolating them into `https://api.github.com/repos/{owner}/{repo}`.

3. **How do you handle GitHub API rate limits without requiring users to sign in?**  
   Each analysis bounds pagination (`30` contributors, `10` commits, max `4` dependency manifests, `1` recursive tree call). If a `403` with `X-RateLimit-Remaining: 0` or `429` occurs on core metadata, RepoSentry translates `X-RateLimit-Reset` into a readable UTC time message. Optional sub-requests degrade gracefully with warnings. Locally, an optional `GITHUB_TOKEN` env var can be set.

4. **Why did you implement the Post/Redirect/Get (PRG) pattern on `POST /`?**  
   Without PRG, refreshing the report page re-submits the POST form, re-running 6–8 GitHub API calls unnecessarily. Redirecting `POST /` → `302` → `GET /report/<pk>/` makes reports bookmarkable locally, refresh-safe, and immediately integrated with history.

5. **How do you prevent duplicate rows in the analysis history database?**  
   `RepositoryAnalysis` stores a `unique=True` `canonical_slug` field (`f"{owner}/{repo}".lower()`) and uses `update_or_create`. Re-analyzing `Django/Django` or `django/django/` updates the existing row's score, `report_data`, and `analyzed_at` timestamp cleanly.

6. **What problem did you solve with `serialize_report_for_storage` and `deserialize_report_from_storage`?**  
   Django's `JSONField` cannot serialize Python `datetime` objects directly, and Django's `|date` template filter expects `datetime` objects rather than ISO strings. The helpers convert `datetime` values to ISO-8601 strings on save (while trimming raw bulk tree arrays to save space) and restore `datetime` instances on read.

7. **How do you protect against XSS from malicious repository descriptions or commit messages?**  
   Django's template engine auto-escapes all context variables by default (`<script>` becomes `&lt;script&gt;`). In `main.js`, dynamic delete modal text uses `textContent` instead of `innerHTML`. I also wrote automated tests asserting `<script>` and `<img onerror=...>` payloads are escaped in rendered HTML.

8. **How do you protect against XML security vulnerabilities when parsing `pom.xml`?**  
   Before calling `xml.etree.ElementTree.fromstring`, `parse_pom_xml` explicitly rejects payloads containing `<!DOCTYPE` or `<!ENTITY` to block entity expansion / XML bomb attacks, and catches `ET.ParseError` cleanly.

9. **How does your structure analyzer avoid unfairly penalizing projects from different languages?**  
   `structure_analyzer.py` inspects manifests and file extensions to classify `Python`, `JavaScript`, `Java`, `HTML/CSS`, `C/C++`, or `Mixed`. Scoring and recommendations check technology-appropriate expectations—for instance, static `HTML/CSS` repositories are never penalized for lacking `package.json`, `requirements.txt`, or unit tests.

10. **How do you handle missing or unavailable GitHub API data fairly?**  
    RepoSentry distinguishes `0` from `None` (`Unavailable`) everywhere. In `scoring.py`, unavailable API sections receive neutral baselines, are marked `Unavailable`/`Partial`, and are listed separately in a missing-data summary instead of giving blind zeros.

11. **Why didn't you use an LLM/AI API to score repositories?**  
    Rule-based Python algorithms are deterministic, free, reproducible, fast, and completely explainable—every single point in `scoring.py` maps to an explicit `+` or `-` reason that can be unit-tested and audited.

12. **How did you test GitHub API integration without flaky network calls or hitting rate limits?**  
    Every API and view test in `analyzer/tests.py` injects a mocked `requests.Session` or patches `analyze_repository` with controlled payloads, testing 404s, 403/429 rate limits, timeouts, connection errors, malformed JSON, and binary files deterministically.

13. **Why is `SECRET_KEY` not hardcoded in `settings.py`?**  
    Hardcoding secrets in repositories is a security anti-pattern. `settings.py` reads `DJANGO_SECRET_KEY` from environment variables (`.env` via `python-dotenv`), enforces it strictly when `DEBUG=False`, and generates an ephemeral key via `get_random_secret_key()` only when `DEBUG=True`.

14. **How did you avoid N+1 API calls when checking nested directories like `.github/workflows` or `tests/`?**  
    Instead of recursively calling `/contents/{dir}` for every folder, RepoSentry makes a single bounded call to `/git/trees/{branch}?recursive=1` and merges it with root `/contents`, handling GitHub's `truncated` flag gracefully if a repo is huge.

15. **What bug did your unit tests catch during development?**  
    During Phase 3, `test_parse_pipfile_pom_and_gradle` caught a multiline regex bug in `GRADLE_STRING_DEP_RE` where trailing `\s*` consumed the newline and indentation before the next dependency line, causing `^` (`re.MULTILINE`) to miss subsequent Gradle dependencies. Restricting it to `[ \t]*` fixed the parser cleanly.

16. **What happens if a repository's README is binary, empty, or huge?**  
    `_decode_github_file_payload` checks size before/after base64 decoding (512 KB cap), scans for NUL bytes, validates strict UTF-8, and checks control-character density. Binary, empty, or oversized READMEs are handled gracefully with clear badges and never crash the report.

---

## F. Possible Future Enhancements

- Real vulnerability matching via the OSV API (`osv.dev`).
- Side-by-side repository comparison and longitudinal score history charts.
- Support for Go (`go.mod`), Rust (`Cargo.toml`), and PHP (`composer.json`).
- Exportable PDF/Markdown reports and optional GitHub OAuth for private repos.
