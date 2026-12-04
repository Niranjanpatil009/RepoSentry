# RepoSentry Testing Guide & Coverage

## 1. Running Automated Tests

All automated tests live in `analyzer/tests.py` and use Django's `TestCase` framework with `unittest.mock` so **no live internet connection or GitHub API quota is required**.

```powershell
# Run Django system checks
python manage.py check

# Verify no pending model migrations exist
python manage.py makemigrations --check --dry-run

# Run full automated test suite with verbose output
python manage.py test -v 2
```

---

## 2. Test Suite Coverage (40 Tests)

| Test Class | Count | What Is Verified |
| :--- | :---: | :--- |
| `GitHubURLValidationTests` | 2 | Valid canonical/www/`.git` URLs; rejection of non-GitHub domains, credentials in URLs, custom ports, extra path segments, query/fragment injection, spaces, invalid owner/repo chars |
| `GitHubAPIIntegrationTests` | 6 | Endpoint URL/param construction, directory-first sorting, `Link` header pagination, `404`, `403`/`429` rate limits, `403` private/restricted access, timeouts, connection errors, invalid JSON |
| `RepositoryViewTests` | 4 | Landing page GET, invalid URL error banner, PRG POST submission + SQLite save + XSS escaping (`<script>`, `<img>` payloads), API error handling on POST |
| `ReadmeAnalyzerTests` | 5 | Markdown & reStructuredText headings, 7-section detection, missing README, empty README, binary and oversized README safe handling |
| `StructureAnalyzerTests` | 3 | Python, JavaScript, and Java project detection, test directory/file detection, missing file detection, technology-aware non-penalization |
| `DependencyAnalyzerTests` | 5 | `requirements.txt`, `package.json`, `pyproject.toml` (PEP 621 + Poetry), `Pipfile`, `pom.xml`, `build.gradle`, and malformed JSON/TOML/XML `DOCTYPE` rejection |
| `ActivityAnalyzerTests` | 2 | Recent commit activity classification, distinguishing unavailable API data (`None`) from `0`, metadata-only update warning |
| `CentralAnalyzerIntegrationTests` | 2 | End-to-end mocked orchestration combining all analyzers + scoring + recommendations, partial optional API failure resilience |
| `HealthScoringTests` | 5 | `80/60/40/0` classification boundaries, 100/100 Python score, low-scoring incomplete repo, `HTML/CSS` technology-aware exemptions, neutral baselines for unavailable API data |
| `RecommendationEngineTests` | 2 | Priority ordering (`High` → `Medium` → `Low`), `why_it_matters` explanations, malformed/stale triggers, avoiding false manifest/test warnings on static `HTML/CSS` |
| `AnalysisHistoryTests` | 4 | `datetime` JSON serialization/deserialization round-trip, duplicate prevention via `canonical_slug`, history list/search/detail/delete flow, `404` after deletion, strict CSRF `403` checks |

---

## 3. Manual End-to-End Verification Checklist

When demonstrating live with internet access:
1. Submit `https://github.com/django/django` or `https://github.com/pallets/flask` on `/`.
2. Confirm HTTP `302` redirect to `/report/<pk>/` and inspect the score gauge, 6 category breakdowns, recommendations, README audit, structure, dependencies, and commits.
3. Navigate to `/history/`, verify the repository appears, test the search filter, reopen the report, test `Re-analyze`, and test `Delete` with the confirmation modal.
4. Submit an invalid URL (e.g., `https://gitlab.com/a/b`) and a nonexistent GitHub repo URL to confirm clean error banners without tracebacks.
