# RepoSentry – GitHub Repository Health Analyzer

> **Understand Your Repository. Improve Your Code Quality.**

RepoSentry is a full-stack Python & Django web application that inspects public GitHub repositories via the official GitHub REST API, analyzes documentation, project structure, dependencies, and development activity using deterministic rule-based Python engines, and produces a transparent 100-point health report with prioritized recommendations.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Problem Statement](#2-problem-statement)
3. [Objectives](#3-objectives)
4. [Main Features](#4-main-features)
5. [Technology Stack](#5-technology-stack)
6. [Architecture & Workflow](#6-architecture--workflow)
7. [GitHub REST API Integration](#7-github-rest-api-integration)
8. [Repository Analysis Methodology](#8-repository-analysis-methodology)
9. [Health Scoring Formula & Categories](#9-health-scoring-formula--categories)
10. [Installation Instructions (Windows)](#10-installation-instructions-windows)
11. [How to Run the Application](#11-how-to-run-the-application)
12. [Testing Instructions](#12-testing-instructions)
13. [Screenshots](#13-screenshots)
14. [Future Enhancements](#14-future-enhancements)
15. [Limitations](#15-limitations)
16. [Author Information](#16-author-information)

---

## 1. Project Overview

Software engineering teams, open-source maintainers, and technical recruiters regularly evaluate GitHub repositories to assess whether a project is well-documented, structured cleanly, and ready for collaboration. RepoSentry automates this first-pass engineering audit without requiring paid AI APIs, subscriptions, GitHub personal access tokens, or cloning untrusted code onto your machine.

Users submit any public GitHub URL (such as `https://github.com/django/django`), and RepoSentry fetches real metadata, directory trees, README content, dependency manifests, contributors, and recent commits to generate an actionable health dashboard saved in SQLite history.

---

## 2. Problem Statement

Evaluating repository quality manually involves clicking through multiple tabs—checking whether a README explains installation and usage, verifying `.gitignore` and `LICENSE`, inspecting dependency manifests for pinned versions, looking for automated tests and CI workflows, and reviewing commit history. Many existing analysis tools are either opaque black-box scores, paid SaaS products, or language-specific scripts that penalize repositories for conventions that do not apply to their stack.

---

## 3. Objectives

- Validate public GitHub repository URLs safely and prevent URL manipulation.
- Query the official GitHub REST API cleanly with bounded requests, timeouts, and graceful error handling.
- Perform deterministic, technology-aware rule-based analysis in modular Python packages.
- Calculate a transparent `0–100` health score explaining every awarded and deducted point.
- Generate practical, priority-ranked recommendations explaining *why* each improvement matters.
- Persist analysis reports in SQLite so users can revisit, search, re-analyze, or delete past inspections.

---

## 4. Main Features

- **Developer SaaS Landing Page**: Clean dark-navy/light-surface UI with quick example repositories (`django/django`, `pallets/flask`, `expressjs/express`) and recent analysis shortcuts.
- **Strict GitHub URL Validation**: Accepts canonical `github.com/{owner}/{repo}` URLs while rejecting non-GitHub hosts, credentials in URLs, custom ports, malformed paths, and query/fragment injection.
- **Repository Overview & Metadata**: Displays owner avatar/profile, description, visibility, primary language, detected stacks, license, created/updated/pushed dates, stars, forks, open issues, and contributors—explicitly distinguishing `0` from `Unavailable`.
- **README Depth Analyzer**: Inspects `README.md`, `README.rst`, `README.txt`, and variants for word count, headings (Markdown ATX/Setext, reStructuredText, HTML), and 7 core sections (`Overview`, `Installation`, `Usage`, `Features`, `Technology Stack`, `Contribution Guidelines`, `License Information`).
- **Technology-Aware Structure Analyzer**: Detects `Python`, `JavaScript`, `Java`, `HTML/CSS`, `C/C++`, `Mixed`, or `Other` projects and checks stack-appropriate conventions without penalizing irrelevant files.
- **Multi-Format Dependency Inventory**: Safely parses `requirements.txt`, `pyproject.toml` (PEP 621 & Poetry), `Pipfile`, `package.json`, `pom.xml`, and `build.gradle` / `build.gradle.kts` without installing or executing repository code.
- **Development Activity Summary**: Evaluates commit recency, contributor presence, and repository timestamps while distinguishing metadata updates from code pushes.
- **Transparent 100-Point Health Score & Classification**: Visual circular score gauge, `Excellent` / `Good` / `Needs Improvement` / `Poor` classification, 6-category breakdown, and separate missing-data reporting.
- **Actionable Recommendations Engine**: Generates `High`, `Medium`, and `Low` priority suggestions tied directly to detected gaps.
- **Persistent Analysis History**: Stores reports in SQLite (`RepositoryAnalysis`), prevents duplicate entries per repository (`canonical_slug`), and supports search filtering, reopening reports, re-analyzing, and deleting with confirmation.

---

## 5. Technology Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Backend Framework** | Python 3.12, Django 5.2 | Routing, views, templates, ORM, CSRF protection, test runner |
| **HTTP Client** | `requests` | Safe synchronous calls to `api.github.com` with connect/read timeouts |
| **Configuration** | `python-dotenv` | Environment-based configuration via `.env` |
| **Database** | SQLite (`db.sqlite3`) | Local persistence of `RepositoryAnalysis` history |
| **Frontend** | HTML5, CSS3, Bootstrap 5.3, Bootstrap Icons, Vanilla JavaScript | Responsive UI, score ring SVG, modals, and loading states |
| **Testing** | Django `TestCase`, `unittest.mock` | Automated mocked unit and integration test suite |

---

## 6. Architecture & Workflow

```text
reposentry/
├── manage.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── docs/
│   ├── ARCHITECTURE.md
│   ├── SCORING.md
│   ├── TESTING.md
│   ├── FUTURE_SCOPE.md
│   └── INTERVIEW_PREPARATION.md
├── reposentry/
│   ├── settings.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
├── analyzer/
│   ├── github_api.py           # URL validation & bounded GitHub REST API client
│   ├── readme_analyzer.py      # README word count, headings & 7-section audit
│   ├── structure_analyzer.py   # Tech-aware tree/component inspection
│   ├── dependency_analyzer.py  # Safe multi-format manifest parser
│   ├── activity_analyzer.py    # Commit, contributor & timestamp analysis
│   ├── analyzer.py             # Central orchestrator combining all analyzers
│   ├── scoring.py              # 6-category 100-point transparent scoring engine
│   ├── recommendations.py      # Priority-ranked recommendation generator
│   ├── models.py               # RepositoryAnalysis model & JSON serialization
│   ├── views.py                # Home, PRG report detail, history & delete views
│   ├── urls.py                 # App URL routing
│   ├── admin.py                # Django admin registration
│   └── tests.py                # 40 mocked unit & integration tests
├── templates/
│   ├── base.html
│   ├── home.html
│   ├── report.html
│   ├── history.html
│   └── confirm_delete.html
└── static/
    ├── css/style.css
    └── js/main.js
```

**Request Workflow (Post/Redirect/Get):**
1. User submits a GitHub URL on `/` (`POST`, CSRF-protected).
2. `github_api.parse_github_url` validates the URL and extracts `(owner, repo)`.
3. `analyzer.analyze_repository` fetches core metadata, contents, contributors, commits, bounded recursive tree, README, and up to 4 dependency manifests.
4. Specialized analyzers inspect each artifact; `scoring.py` computes the 100-point score; `recommendations.py` builds prioritized suggestions.
5. `RepositoryAnalysis.save_from_report` upserts the report in SQLite (`canonical_slug` prevents duplicates).
6. Django redirects (`302`) to `/report/<pk>/`, rendering `report.html` cleanly and safely escaping all repository-derived content.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full details.

---

## 7. GitHub REST API Integration

RepoSentry communicates exclusively with `https://api.github.com` over HTTPS using `DEFAULT_TIMEOUT = (5, 10)` seconds and safe headers (`Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`, `User-Agent: RepoSentry-Analyzer/1.0`):

- `GET /repos/{owner}/{repo}` — Repository metadata, stars, forks, open issues, license, default branch, and timestamps.
- `GET /repos/{owner}/{repo}/contents?ref={branch}` — Root-level files and directories.
- `GET /repos/{owner}/{repo}/contributors?per_page=30&page=1` — Top contributors and `Link` pagination check.
- `GET /repos/{owner}/{repo}/commits?per_page=10&page=1&sha={branch}` — Recent commits on the default branch.
- `GET /repos/{owner}/{repo}/git/trees/{branch}?recursive=1` — Bounded repository tree for nested file/test/CI detection.
- `GET /repos/{owner}/{repo}/readme?ref={branch}` — Official README resolution with a 512 KB size limit and binary guard.
- `GET /repos/{owner}/{repo}/contents/{path}?ref={branch}` — Bounded manifest retrieval (up to 4 manifests, 256 KB limit each).

Unauthenticated requests work out of the box (subject to GitHub's 60 requests/hour IP limit). An optional `GITHUB_TOKEN` environment variable can be configured locally if higher rate limits are needed.

---

## 8. Repository Analysis Methodology

- **Untrusted Input Safety**: RepoSentry never runs `git clone`, executes repository code, or runs `pip`/`npm` on analyzed projects. Binary files, oversized files, and XML `DOCTYPE`/`ENTITY` declarations are rejected safely.
- **Partial Failure Resilience**: If an optional API endpoint (such as `/git/trees` or `/readme`) fails or hits a rate limit after core metadata succeeds, `analyzer.py` attaches a warning and completes the remaining analysis instead of discarding the report.
- **No Inflated Claims**: Detecting headings in a README confirms section structure—not technical correctness. Dependency parsing inventories declared packages—it does not claim vulnerability status without an advisory feed.

---

## 9. Health Scoring Formula & Categories

RepoSentry evaluates repositories on a deterministic **0–100 point scale** across six weighted categories:

| Category | Max Weight | Primary Evaluation Signals |
| :--- | :---: | :--- |
| **README Quality** | 20 | README presence, readability, word depth, headings, Overview/Installation/Usage/Features/Tech sections |
| **Project Structure** | 20 | Identified tech stack, source directory layout, `.gitignore`, README location, root separation |
| **Dependency Management** | 15 | Stack-appropriate manifest presence, clean parsing without errors, version constraints |
| **Repository Activity** | 15 | Latest commit recency, commit sample depth, contributor presence |
| **Documentation & Configuration** | 15 | License file/metadata, README contribution & license sections, description, linter/env/Docker config |
| **Development Practices** | 15 | Test directories/files, CI/CD workflows (`.github/workflows`, etc.), linter/container setup |
| **Total** | **100** | |

**Health Classifications:**
- **80–100**: `Excellent`
- **60–79**: `Good`
- **40–59**: `Needs Improvement`
- **0–39**: `Poor`

Full point rules, technology-aware exemptions, and missing-data neutral baselines are documented in [docs/SCORING.md](docs/SCORING.md).

---

## 10. Installation Instructions (Windows)

### Prerequisites
- Python 3.12+ installed and added to `PATH`
- Git (optional, for cloning/version control)

### 1. Clone or Open the Project Folder
```powershell
cd path\to\reposentry
```

### 2. Virtual Environment Setup
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 3. Dependency Installation
```powershell
pip install -r requirements.txt
```

### 4. Environment Configuration (Optional for Local Dev)
Copy `.env.example` to `.env` and customize values if desired:
```powershell
Copy-Item .env.example .env
```
When `DJANGO_DEBUG=True` and `DJANGO_SECRET_KEY` is unset, `settings.py` generates an ephemeral key for local development. When `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY` is strictly required.

### 5. Database Migration
```powershell
python manage.py migrate
```

---

## 11. How to Run the Application

Start the Django development server:
```powershell
python manage.py runserver
```

Open your browser and visit:
- Landing Page: `http://127.0.0.1:8000/`
- Analysis History: `http://127.0.0.1:8000/history/`

Enter a public GitHub repository URL such as `https://github.com/django/django` or `https://github.com/pallets/flask` and click **Analyze Repository**.

---

## 12. Testing Instructions

Run Django system checks, migration verification, and the full mocked test suite:
```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test -v 2
```

All 40 automated tests use mocked HTTP responses (`unittest.mock`) and run cleanly offline without hitting live GitHub rate limits. See [docs/TESTING.md](docs/TESTING.md) for coverage details.

---

## 13. Screenshots

To include screenshots in your GitHub portfolio after running the app locally, capture images of the following views and place them in a `docs/screenshots/` folder:

- `landing-page.png` — RepoSentry hero search bar, feature overview, and recent analyses strip (`/`).
- `health-report-dashboard.png` — Overall health score gauge, 6-category breakdown, and priority recommendations (`/report/<id>/`).
- `repository-intelligence.png` — README audit, project structure checks, dependency table, and activity overview (`/report/<id>/`).
- `analysis-history.png` — Searchable saved analysis history with re-analyze and delete confirmation modal (`/history/`).

*(No pre-captured screenshots are bundled yet; add real captures from your local demo run before publishing.)*

---

## 14. Future Enhancements

- Integration with OSV / GitHub Advisory Database for genuine CVE vulnerability lookups.
- Side-by-side comparison of two repositories or historical score trends over time.
- Exportable PDF / JSON / Markdown audit reports.
- Optional GitHub OAuth sign-in for private repository inspection.

See [docs/FUTURE_SCOPE.md](docs/FUTURE_SCOPE.md) for the full roadmap.

---

## 15. Limitations

- **Public Repositories Only**: Private repositories cannot be inspected without an authorized token.
- **GitHub API Rate Limits**: Unauthenticated requests are capped at 60 requests/hour per IP (each full inspection uses ~6–8 API requests).
- **Large Repository Tree Truncation**: On massive monorepos, GitHub's `git/trees?recursive=1` endpoint may return `truncated: true`; RepoSentry falls back to root contents plus available truncated entries.
- **Static Heuristic Scope**: RepoSentry evaluates observable structure, documentation, dependency manifests, and commit signals—it does not run static AST security scanners, execute test suites, or certify code quality.

---

## 16. Author Information

- **Project**: RepoSentry – GitHub Repository Health Analyzer
- **Author**: *[Your Name]*
- **GitHub**: *[Your GitHub Profile URL]*
- **Portfolio / Contact**: *[Your LinkedIn or Email]*
