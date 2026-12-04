"""Practical, priority-ranked recommendation engine for RepoSentry."""

from __future__ import annotations

from typing import Any

PRIORITY_ORDER = {'High': 0, 'Medium': 1, 'Low': 2}
PRIORITY_BADGE = {
    'High': 'danger',
    'Medium': 'warning',
    'Low': 'info',
}


def _add_recommendation(
    items: list[dict[str, str]],
    seen_keys: set[str],
    *,
    key: str,
    priority: str,
    category: str,
    title: str,
    description: str,
    why_it_matters: str,
) -> None:
    """Append a unique recommendation entry preserving deterministic fields."""
    if key in seen_keys:
        return
    seen_keys.add(key)
    items.append(
        {
            'key': key,
            'priority': priority,
            'priority_badge': PRIORITY_BADGE.get(priority, 'secondary'),
            'category': category,
            'title': title,
            'description': description,
            'why_it_matters': why_it_matters,
        }
    )


def generate_recommendations(
    analysis: dict[str, Any],
    health_score: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Generate actionable engineering recommendations derived strictly from actual findings."""
    metadata = analysis.get('metadata', {})
    readme = analysis.get('readme', {})
    structure = analysis.get('structure', {})
    dependencies = analysis.get('dependencies', {})
    activity = analysis.get('activity', {})

    recommendations: list[dict[str, str]] = []
    seen_keys: set[str] = set()

    project_type = structure.get('project_type', 'Other')
    components = structure.get('components', {})

    # 1. README recommendations
    if readme.get('available', False):
        if not readme.get('exists'):
            _add_recommendation(
                recommendations,
                seen_keys,
                key='missing_readme',
                priority='High',
                category='README Quality',
                title='Add a detailed README.md',
                description='No README file was detected in the repository. Create a README covering project purpose, setup steps, and usage examples.',
                why_it_matters='A clear README is the primary onboarding entry point for new developers, users, and reviewers.',
            )
        elif readme.get('is_empty'):
            _add_recommendation(
                recommendations,
                seen_keys,
                key='empty_readme',
                priority='High',
                category='README Quality',
                title='Populate the empty README file',
                description=f"{readme.get('file_name', 'README')} exists but contains no readable text.",
                why_it_matters='An empty README leaves visitors without installation, usage, or architecture context.',
            )
        elif not readme.get('is_binary') and not readme.get('too_large'):
            sections = readme.get('sections', {})
            if not sections.get('installation', {}).get('present'):
                _add_recommendation(
                    recommendations,
                    seen_keys,
                    key='missing_readme_install',
                    priority='Medium',
                    category='README Quality',
                    title='Document installation instructions in README',
                    description='No Installation or Setup heading was detected in the README.',
                    why_it_matters='Step-by-step setup instructions prevent environment friction when contributors or evaluators run the project locally.',
                )
            if not sections.get('usage', {}).get('present'):
                _add_recommendation(
                    recommendations,
                    seen_keys,
                    key='missing_readme_usage',
                    priority='Medium',
                    category='README Quality',
                    title='Add usage examples to README',
                    description='No Usage or Examples section was detected in the README.',
                    why_it_matters='Concrete commands, screenshots, or API snippets demonstrate how the software works in practice.',
                )
            if not sections.get('contribution', {}).get('present'):
                _add_recommendation(
                    recommendations,
                    seen_keys,
                    key='missing_readme_contributing',
                    priority='Low',
                    category='Documentation & Configuration',
                    title='Add contribution guidelines',
                    description='Consider adding a Contributing section or CONTRIBUTING.md explaining branch, testing, and pull request conventions.',
                    why_it_matters='Clear contribution expectations encourage consistent code quality from outside collaborators.',
                )
            if (readme.get('word_count') or 0) < 80:
                _add_recommendation(
                    recommendations,
                    seen_keys,
                    key='brief_readme',
                    priority='Medium',
                    category='README Quality',
                    title='Expand README documentation depth',
                    description=f"The current README has approximately {readme.get('word_count', 0)} words.",
                    why_it_matters='Adding architectural context, prerequisites, and troubleshooting notes reduces onboarding ambiguity.',
                )

    # 2. Structure & Configuration recommendations
    if structure.get('available', False):
        if not components.get('gitignore', {}).get('present'):
            _add_recommendation(
                recommendations,
                seen_keys,
                key='missing_gitignore',
                priority='High',
                category='Project Structure',
                title='Add a suitable .gitignore file',
                description=f'No .gitignore file was found for this {project_type} repository.',
                why_it_matters='A proper .gitignore prevents build artifacts, caches, virtual environments, and sensitive local files from being committed.',
            )

        has_license = components.get('license', {}).get('present', False) or bool(metadata.get('license_name'))
        if not has_license:
            _add_recommendation(
                recommendations,
                seen_keys,
                key='missing_license',
                priority='Medium',
                category='Documentation & Configuration',
                title='Add a LICENSE file',
                description='No open-source license was detected in the repository root or GitHub metadata.',
                why_it_matters='Without an explicit license, potential users and organizations cannot legally determine how they may use or modify the code.',
            )

        # Technology-aware dependency manifest recommendation
        has_manifest = components.get('dependency_manifests', {}).get('present', False)
        if not has_manifest and project_type in {'Python', 'JavaScript', 'Java', 'Mixed'}:
            expected = {
                'Python': 'requirements.txt or pyproject.toml',
                'JavaScript': 'package.json',
                'Java': 'pom.xml or build.gradle',
                'Mixed': 'appropriate manifest files (e.g., requirements.txt, package.json)',
            }[project_type]
            _add_recommendation(
                recommendations,
                seen_keys,
                key='missing_dependency_manifest',
                priority='High',
                category='Dependency Management',
                title='Add an appropriate dependency manifest',
                description=f'No {expected} was detected for this {project_type} repository.',
                why_it_matters='Explicit dependency manifests enable reproducible installations and automated tooling integration.',
            )

        # Testing recommendation (skip for static HTML/CSS)
        if not components.get('tests', {}).get('present') and project_type != 'HTML/CSS':
            _add_recommendation(
                recommendations,
                seen_keys,
                key='missing_tests',
                priority='High',
                category='Development Practices',
                title='Add automated tests',
                description=f'No dedicated test directory or test files were detected for this {project_type} project.',
                why_it_matters='Automated unit and integration tests catch regressions early and increase confidence in refactoring.',
            )

        # CI/CD recommendation
        if not components.get('ci_cd', {}).get('present') and project_type != 'HTML/CSS':
            _add_recommendation(
                recommendations,
                seen_keys,
                key='missing_ci',
                priority='Medium',
                category='Development Practices',
                title='Configure CI/CD workflows (e.g., GitHub Actions)',
                description='No workflow configuration was found under .github/workflows or common CI config paths.',
                why_it_matters='Continuous integration automatically runs tests and linters on every pull request before code is merged.',
            )

        if not components.get('config_files', {}).get('present') and not components.get('env_example', {}).get('present'):
            _add_recommendation(
                recommendations,
                seen_keys,
                key='missing_config_tooling',
                priority='Low',
                category='Documentation & Configuration',
                title='Add linter/formatter or environment template configuration',
                description='No linter/formatter configuration or .env.example template was detected.',
                why_it_matters='Shared configuration files keep code style consistent and clarify required environment variables.',
            )

    # 3. Dependency quality recommendations
    if dependencies.get('parse_errors'):
        failed_files = ', '.join(err.get('file', 'manifest') for err in dependencies['parse_errors'])
        _add_recommendation(
            recommendations,
            seen_keys,
            key='malformed_manifest',
            priority='High',
            category='Dependency Management',
            title='Fix syntax issues in dependency manifest',
            description=f'Could not cleanly parse: {failed_files}.',
            why_it_matters='Malformed dependency files break automated installs, CI builds, and package tooling.',
        )
    elif dependencies.get('dependencies'):
        dep_items = dependencies['dependencies']
        unspecified = [d for d in dep_items if 'unspecified' in d.get('version', '').lower()]
        if len(unspecified) > (len(dep_items) * 0.5):
            _add_recommendation(
                recommendations,
                seen_keys,
                key='unpinned_dependencies',
                priority='Low',
                category='Dependency Management',
                title='Pin dependency version constraints',
                description=f'{len(unspecified)} of {len(dep_items)} detected dependencies do not specify version ranges.',
                why_it_matters='Version bounds prevent unexpected breaking upgrades across developer machines and deployments.',
            )

    # 4. Metadata & Activity recommendations
    if not metadata.get('description'):
        _add_recommendation(
            recommendations,
            seen_keys,
            key='missing_repo_description',
            priority='Low',
            category='Documentation & Configuration',
            title='Add a GitHub repository description',
            description='The GitHub repository metadata currently has no short description.',
            why_it_matters='A concise repository summary improves discoverability on GitHub search and portfolio reviews.',
        )

    age_days = activity.get('latest_commit_age_days')
    if activity.get('commits_available') and age_days is not None and age_days > 365:
        _add_recommendation(
            recommendations,
            seen_keys,
            key='stale_commit_activity',
            priority='Medium',
            category='Repository Activity',
            title='Review and update project maintenance status',
            description=f'The latest sampled commit was {age_days} days ago. If the project is stable or archived, note its maintenance status in the README.',
            why_it_matters='Clarifying whether an older repository is actively maintained, feature-complete, or archived sets clear expectations for users.',
        )

    recommendations.sort(key=lambda item: (PRIORITY_ORDER.get(item['priority'], 99), item['title']))
    return recommendations
