# RepoSentry Health Scoring Methodology

RepoSentry uses a deterministic, transparent **0–100 point scoring model** implemented in `analyzer/scoring.py`. Every point awarded or deducted is surfaced directly on the dashboard alongside any missing API data.

> **Scope Disclaimer:** The health score measures observable repository documentation, organization, dependency hygiene, and activity signals. It is not an industry certification or automated security audit.

---

## 1. Category Weights (Total = 100 Points)

| # | Category | Max Points | Key Signals Evaluated |
| :---: | :--- | :---: | :--- |
| 1 | **README Quality** | 20 | Existence, readable text, word count, headings, Overview, Installation, Usage, Features / Tech Stack |
| 2 | **Project Structure** | 20 | Recognized stack, source directories, `.gitignore`, README location, subdirectory organization |
| 3 | **Dependency Management** | 15 | Stack-appropriate manifest detection, clean parsing without errors, version constraints |
| 4 | **Repository Activity** | 15 | Latest commit recency, sampled commit depth, contributor count |
| 5 | **Documentation & Configuration** | 15 | `LICENSE` presence, README contribution & license sections, repo description, config/env/Docker files |
| 6 | **Development Practices** | 15 | Automated test directories/files, CI/CD workflows, linter/container configuration |

---

## 2. Detailed Point Breakdown

### Category 1: README Quality (20 pts)
- **Readable README exists**: `+5` (empty/binary/oversized README receives `+2` for presence only)
- **Word depth**: `>= 150` words (`+4`), `80–149` (`+3`), `30–79` (`+2`), `< 30` (`+1`)
- **Heading structure**: `>= 4` headings (`+3`), `2–3` (`+2`), `1` (`+1`), `0` (`+0`)
- **Essential sections**: Project Overview (`+2`), Installation (`+2`), Usage (`+2`), Features and Technology Stack (`+2` for both, `+1` for one)

### Category 2: Project Structure (20 pts)
- **Recognized project stack**: Specific stack detected (`+4`), unclassified `Other` (`+2`)
- **Source organization**: Standard source directory or Python package root (`+5`), generic subdirectories (`+3`), root-only files (`+1`)
- **`.gitignore` present**: `+4`
- **README present in structure**: `+3`
- **Modular root directory separation**: `>= 1` root directory (`+4`), flat layout (`+2`)

### Category 3: Dependency Management (15 pts)
- **Manifest detected**: `+7`
- **Clean parse (no syntax errors)**: `+4` (`+2` if mixed valid & invalid manifests)
- **Version constraints**: `>= 70%` dependencies pinned (`+4`), `30–69%` (`+3`), `< 30%` (`+2`), valid manifest with 0 runtime deps (`+2`)
- **Technology-aware exemption**: Static `HTML/CSS` repositories without package manifests receive `15/15` with an explicit note. `C/C++` repositories with `CMakeLists.txt` / `Makefile` / `meson.build` receive `13/15`.

### Category 4: Repository Activity (15 pts)
- **Latest commit recency**: `<= 30d` (`+7`), `31–90d` (`+6`), `91–180d` (`+5`), `181–365d` (`+3`), `> 365d` (`+2`), confirmed `0` commits (`+0`)
- **Commit sample depth**: `>= 5` commits sampled (`+3`), `1–4` (`+2`)
- **Contributors**: `>= 3` (`+5`), `2` (`+4`), `1` (`+3`), `0` (`+0`)
- *Fairness rule:* Stars and forks do **not** contribute points to code quality/health, and older repositories are not labeled "abandoned" solely from commit age.

### Category 5: Documentation & Configuration (15 pts)
- **License configured (`LICENSE` file or GitHub license metadata)**: `+5`
- **README Contribution Guidelines section**: `+3`
- **README License reference (or configured license)**: `+2`
- **GitHub repository description present**: `+2`
- **Tooling / Environment setup** (`.env.example`, linter/formatter configs, or `Dockerfile`): `2+` signals (`+3`), `1` signal (`+2`)

### Category 6: Development Practices (15 pts)
- **Automated testing** (`tests/` dir and/or test files): both dir & files (`+8`), single artifact (`+6`), missing (`+0`)
- **CI/CD workflows** (`.github/workflows/*.yml`, `.gitlab-ci.yml`, etc.): `+5`
- **Code quality / container config** (linters or Docker): `+2`
- **Technology-aware exemption**: Static `HTML/CSS` sites are not penalized for lacking unit tests (`+12` baseline, plus `+3` if CI workflow exists).

---

## 3. Handling Unavailable API Data

When a GitHub API sub-request fails or is unavailable (e.g., contributor list disabled on a massive repository, or rate limit reached during README fetch), RepoSentry:
1. Marks that category's status as `Unavailable` or `Partial`.
2. Applies a neutral baseline (rather than penalizing with `0` points).
3. Lists every unavailable metric separately in the **Missing / Unavailable Data** banner so the reviewer knows exactly what was not evaluated.

---

## 4. Health Classification Tiers

| Score Range | Classification | Badge Style | Interpretation |
| :---: | :--- | :--- | :--- |
| **80 – 100** | `Excellent` | Green (`success`) | Strong documentation, structure, dependency hygiene, and maintenance signals |
| **60 – 79** | `Good` | Blue (`primary`) | Solid engineering fundamentals with targeted areas to improve |
| **40 – 59** | `Needs Improvement` | Amber (`warning`) | Core foundations exist, but key documentation or engineering practices are missing |
| **0 – 39** | `Poor` | Red (`danger`) | Significant documentation, organizational, or tooling gaps detected |
