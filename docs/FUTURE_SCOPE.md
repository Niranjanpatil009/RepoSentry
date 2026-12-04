# RepoSentry Future Scope & Roadmap

RepoSentry is currently a single-user, rule-based public GitHub repository health analyzer backed by SQLite. Logical next enhancements include:

1. **Verified Vulnerability Scanning**: Integrate the free OSV (`osv.dev`) or GitHub Advisory Database API to cross-reference parsed dependency names and versions against known CVEs.
2. **Side-by-Side Repository Comparison**: Allow comparing two saved `RepositoryAnalysis` records across all 6 health categories and dependency footprints.
3. **Historical Score Tracking**: Store timestamped snapshots (instead of overwriting `canonical_slug`) or keep a child `ScoreSnapshot` table so teams can chart health score trends over time.
4. **Report Export**: Add downloadable JSON, Markdown, and PDF report exports for engineering reviews and portfolio attachments.
5. **Additional Ecosystems**: Extend `dependency_analyzer.py` and `structure_analyzer.py` to parse Go (`go.mod`), Rust (`Cargo.toml`), Ruby (`Gemfile`), and PHP (`composer.json`).
6. **Optional GitHub OAuth & Caching**: Support user login with GitHub OAuth to analyze private repositories and cache GitHub API `ETag` responses to conserve rate-limit quota.
7. **Production Deployment Hardening**: Configure PostgreSQL, `WhiteNoise` or CDN static serving, Gunicorn/Uvicorn, and structured logging when deploying beyond local evaluation.
