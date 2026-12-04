# RepoSentry System Architecture

## 1. High-Level Design

RepoSentry follows Django's Model-Template-View (MTV) architecture layered with an isolated, pure-Python domain engine inside `analyzer/`. Views remain thin: they validate HTTP methods/CSRF, call the orchestrator, persist summary + report snapshots to SQLite, and render auto-escaped HTML templates.

```text
Browser (Bootstrap 5 + Vanilla JS)
   │
   │  POST / (CSRF + repo_url)
   ▼
analyzer/views.py :: home()
   │
   ▼
analyzer/analyzer.py :: analyze_repository(repo_url)
   ├──► analyzer/github_api.py        ──► GitHub REST API (https://api.github.com)
   ├──► analyzer/readme_analyzer.py
   ├──► analyzer/structure_analyzer.py
   ├──► analyzer/dependency_analyzer.py
   ├──► analyzer/activity_analyzer.py
   ├──► analyzer/scoring.py
   └──► analyzer/recommendations.py
   │
   ▼
analyzer/models.py :: RepositoryAnalysis.save_from_report(report)  ──► SQLite (db.sqlite3)
   │
   │  302 Redirect (PRG Pattern)
   ▼
GET /report/<pk>/ ──► analyzer/views.py :: report_detail() ──► templates/report.html
```

## 2. Module Responsibilities

| Module | Responsibility | Key Functions / Classes |
| :--- | :--- | :--- |
| `analyzer/github_api.py` | Strict URL validation, bounded REST calls, timeouts, rate-limit & error translation | `parse_github_url`, `fetch_repository_overview`, `fetch_repository_tree`, `fetch_readme_file`, `fetch_file_content`, `GitHubAPIError` subclasses |
| `analyzer/readme_analyzer.py` | Evaluates README presence, size, word count, headings, and 7 documentation sections | `analyze_readme` |
| `analyzer/structure_analyzer.py` | Combines root contents and recursive tree to classify project type and detect components | `analyze_structure` |
| `analyzer/dependency_analyzer.py` | Safely parses 6 manifest formats without installing or executing repository code | `parse_requirements_txt`, `parse_pyproject_toml`, `parse_pipfile`, `parse_package_json`, `parse_pom_xml`, `parse_gradle_build`, `analyze_dependencies` |
| `analyzer/activity_analyzer.py` | Summarizes commit recency, contributor counts, and metadata-vs-push distinctions | `analyze_activity` |
| `analyzer/analyzer.py` | Orchestrates API retrieval, handles partial optional failures gracefully, aggregates findings | `analyze_repository` |
| `analyzer/scoring.py` | Computes transparent 0–100 score across 6 weighted categories and assigns classification | `calculate_health_score`, `classify_health_score` |
| `analyzer/recommendations.py` | Converts observed deductions/gaps into priority-ranked engineering actions | `generate_recommendations` |
| `analyzer/models.py` | Persists analysis snapshots in SQLite with deduplication and datetime JSON round-trip | `RepositoryAnalysis`, `serialize_report_for_storage`, `deserialize_report_from_storage` |
| `analyzer/views.py` | Thin HTTP handlers implementing PRG, history search, and confirmed deletion | `home`, `report_detail`, `history`, `delete_history` |

## 3. Request & Data Lifecycle

1. **URL Validation & Safety**: `parse_github_url` enforces `http`/`https`, `github.com`/`www.github.com` hostnames, zero credentials/custom ports/queries/fragments, exactly 2 path segments (`owner/repo`), and strict regex patterns on `owner` and `repo`.
2. **Bounded API Collection**: Core metadata (`GET /repos/{owner}/{repo}`) is required; if it returns 404, 403/429 rate limit, or network failure, a typed `GitHubAPIError` stops execution and renders a friendly banner on `home.html`. Optional fetches (`git/trees`, `readme`, up to 4 dependency manifests) catch `GitHubAPIError` individually and append user-visible warnings rather than crashing the report.
3. **Post/Redirect/Get (PRG) Persistence**: Completed reports are serialized (`datetime` → ISO strings, raw `tree['items']` trimmed to keep SQLite compact) and stored via `update_or_create` keyed by `canonical_slug` (`owner/repo` lowercased). The browser redirects to `/report/<pk>/`, preventing duplicate submissions on page refresh.
4. **History & Re-analysis**: Users can browse `/history/`, filter via ORM `Q` queries, reopen saved reports (restoring `datetime` fields via `deserialize_report_from_storage`), trigger a fresh `Re-analyze` POST, or delete records via confirmation modal / `confirm_delete.html`.

## 4. Security Boundaries

- **No Code Execution**: Repositories are never cloned, imported, or installed.
- **Response Size Caps**: README files are capped at 512 KB and dependency manifests at 256 KB; binary files (NUL bytes, invalid UTF-8, excessive control characters) are skipped.
- **XML Hardening**: `parse_pom_xml` rejects `<!DOCTYPE` and `<!ENTITY` declarations prior to parsing with `xml.etree.ElementTree`.
- **Template Escaping & CSRF**: Django template auto-escaping neutralizes HTML/script payloads inside repository descriptions, filenames, or commit messages. All mutating routes (`POST /`, `POST /history/<pk>/delete/`) enforce Django CSRF middleware.
- **Environment Secrets**: `SECRET_KEY` and optional `GITHUB_TOKEN` are loaded from environment variables (`.env`), never hardcoded.
