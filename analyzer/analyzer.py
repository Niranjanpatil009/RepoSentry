"""Central orchestration engine coordinating all RepoSentry repository analyzers."""

from __future__ import annotations

from typing import Any

import requests

from .activity_analyzer import analyze_activity
from .dependency_analyzer import analyze_dependencies
from .github_api import (
    GitHubAPIError,
    fetch_file_content,
    fetch_readme_file,
    fetch_repository_overview,
    fetch_repository_tree,
)
from .readme_analyzer import analyze_readme
from .recommendations import generate_recommendations
from .scoring import calculate_health_score
from .structure_analyzer import analyze_structure

MAX_DEPENDENCY_FILES_TO_FETCH = 4


def _deduplicate_messages(messages: list[str]) -> list[str]:
    """Preserve order while removing duplicate finding messages."""
    seen: set[str] = set()
    unique: list[str] = []
    for msg in messages:
        if msg and msg not in seen:
            seen.add(msg)
            unique.append(msg)
    return unique


def analyze_repository(
    repo_url: str,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Run full Phase 3 analysis for a public GitHub repository URL.

    Core metadata/URL errors propagate as GitHubAPIError. Optional sub-analysis
    failures degrade gracefully and attach a warning without crashing the report.
    """
    owns_session = session is None
    active_session = session or requests.Session()
    warnings: list[str] = []

    try:
        overview = fetch_repository_overview(repo_url, session=active_session)
        owner = overview['owner_name']
        repo = overview['repo_name']
        metadata = overview['metadata']
        default_branch = metadata.get('default_branch')

        # 1. Optional recursive tree fetch (single bounded API call)
        try:
            tree_data = fetch_repository_tree(
                owner,
                repo,
                branch=default_branch,
                session=active_session,
            )
        except GitHubAPIError as exc:
            tree_data = {
                'available': False,
                'items': [],
                'truncated': False,
                'note': exc.message,
            }
            warnings.append(f'Tree inspection fallback active: {exc.message}')

        # 2. Optional README fetch & analysis
        try:
            readme_raw = fetch_readme_file(
                owner,
                repo,
                branch=default_branch,
                session=active_session,
            )
        except GitHubAPIError as exc:
            readme_raw = {'available': False, 'exists': False, 'note': exc.message}
            warnings.append(f'README inspection unavailable: {exc.message}')
        readme_analysis = analyze_readme(readme_raw)

        # 3. Project structure analysis (uses tree + root contents, zero extra API calls)
        structure_analysis = analyze_structure(
            metadata=metadata,
            contents_data=overview['contents'],
            tree_data=tree_data,
        )

        # 4. Dependency manifest fetch & parsing (bounded to top manifests found)
        manifest_paths = structure_analysis.get('dependency_manifest_paths', [])[
            :MAX_DEPENDENCY_FILES_TO_FETCH
        ]
        fetched_manifests: list[dict[str, Any]] = []
        for path in manifest_paths:
            try:
                fetched = fetch_file_content(
                    owner,
                    repo,
                    file_path=path,
                    branch=default_branch,
                    session=active_session,
                )
            except GitHubAPIError as exc:
                fetched = {
                    'available': False,
                    'exists': True,
                    'path': path,
                    'name': path.rsplit('/', 1)[-1],
                    'note': exc.message,
                }
                warnings.append(f'Could not fetch {path}: {exc.message}')
            fetched_manifests.append(fetched)

        dependency_analysis = analyze_dependencies(fetched_manifests)

        # 5. Activity analysis (uses already-fetched metadata, contributors, commits)
        activity_analysis = analyze_activity(
            metadata=metadata,
            contributors_data=overview['contributors'],
            commits_data=overview['commits'],
        )
    finally:
        if owns_session:
            active_session.close()

    positive_findings = _deduplicate_messages(
        readme_analysis.get('positive_findings', [])
        + structure_analysis.get('positive_findings', [])
        + dependency_analysis.get('positive_findings', [])
        + activity_analysis.get('positive_findings', [])
    )
    improvement_areas = _deduplicate_messages(
        readme_analysis.get('improvement_areas', [])
        + structure_analysis.get('improvement_areas', [])
        + dependency_analysis.get('improvement_areas', [])
        + activity_analysis.get('improvement_areas', [])
    )

    result = {
        **overview,
        'tree': tree_data,
        'readme': readme_analysis,
        'structure': structure_analysis,
        'dependencies': dependency_analysis,
        'activity': activity_analysis,
        'positive_findings': positive_findings,
        'improvement_areas': improvement_areas,
        'warnings': warnings,
    }
    health_score = calculate_health_score(result)
    recommendations = generate_recommendations(result, health_score=health_score)
    result['health_score'] = health_score
    result['recommendations'] = recommendations
    return result
