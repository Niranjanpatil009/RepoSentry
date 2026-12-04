"""Transparent, rule-based 100-point repository health scoring engine for RepoSentry."""

from __future__ import annotations

from typing import Any


def classify_health_score(score: int | float) -> dict[str, str]:
    """Map an overall 0-100 score to a health classification label and styling tokens."""
    numeric = max(0, min(100, round(score)))
    if numeric >= 80:
        return {
            'label': 'Excellent',
            'badge_class': 'success',
            'ring_color': '#16a34a',
            'summary': 'Strong documentation, structure, dependency hygiene, and maintenance signals.',
        }
    if numeric >= 60:
        return {
            'label': 'Good',
            'badge_class': 'primary',
            'ring_color': '#2563eb',
            'summary': 'Solid engineering fundamentals with a few targeted opportunities to improve.',
        }
    if numeric >= 40:
        return {
            'label': 'Needs Improvement',
            'badge_class': 'warning',
            'ring_color': '#d97706',
            'summary': 'Core repository foundations are present, but key documentation or engineering practices are missing.',
        }
    return {
        'label': 'Poor',
        'badge_class': 'danger',
        'ring_color': '#dc2626',
        'summary': 'Significant documentation, organizational, or tooling gaps were detected.',
    }


def _make_category(
    *,
    key: str,
    name: str,
    score: int,
    max_score: int,
    status: str,
    awarded_reasons: list[str],
    deducted_reasons: list[str],
    missing_data: list[str] | None = None,
    applicable_note: str | None = None,
) -> dict[str, Any]:
    """Create a standardized category breakdown record."""
    clamped = max(0, min(max_score, score))
    percentage = round((clamped / max_score) * 100) if max_score > 0 else 0
    return {
        'key': key,
        'name': name,
        'score': clamped,
        'max_score': max_score,
        'percentage': percentage,
        'status': status,
        'awarded_reasons': awarded_reasons,
        'deducted_reasons': deducted_reasons,
        'missing_data': missing_data or [],
        'applicable_note': applicable_note,
    }


def _score_readme_quality(readme: dict[str, Any], structure: dict[str, Any]) -> dict[str, Any]:
    """Category 1: README quality (20 points)."""
    max_score = 20
    awarded: list[str] = []
    deducted: list[str] = []
    missing_data: list[str] = []

    if not readme.get('available', False):
        readme_in_tree = structure.get('components', {}).get('readme', {}).get('present', False)
        neutral = 10 if readme_in_tree else 8
        if readme_in_tree:
            awarded.append('README file was detected in repository structure, but its contents could not be retrieved (+10 neutral baseline).')
        else:
            awarded.append('README inspection was unavailable via API; neutral baseline applied (+8) instead of penalizing missing data.')
        missing_data.append(readme.get('note') or 'README content could not be retrieved from the GitHub API.')
        return _make_category(
            key='readme_quality',
            name='README Quality',
            score=neutral,
            max_score=max_score,
            status='Unavailable',
            awarded_reasons=awarded,
            deducted_reasons=deducted,
            missing_data=missing_data,
        )

    if not readme.get('exists'):
        deducted.append('No README file was found in the repository (-20).')
        return _make_category(
            key='readme_quality',
            name='README Quality',
            score=0,
            max_score=max_score,
            status='Available',
            awarded_reasons=awarded,
            deducted_reasons=deducted,
        )

    if readme.get('is_binary') or readme.get('too_large') or readme.get('is_empty'):
        file_name = readme.get('file_name') or 'README'
        awarded.append(f'{file_name} exists (+2).')
        if readme.get('is_empty'):
            deducted.append(f'{file_name} is empty and contains no readable documentation (-18).')
        elif readme.get('is_binary'):
            deducted.append(f'{file_name} contains binary or non-UTF-8 content (-18).')
        else:
            missing_data.append(f'{file_name} exceeded the inspection size limit; sections were not parsed.')
            return _make_category(
                key='readme_quality',
                name='README Quality',
                score=10,
                max_score=max_score,
                status='Partial',
                awarded_reasons=[f'{file_name} exists (+2), neutral baseline for oversized content (+8).'],
                deducted_reasons=[],
                missing_data=missing_data,
            )
        return _make_category(
            key='readme_quality',
            name='README Quality',
            score=2,
            max_score=max_score,
            status='Available',
            awarded_reasons=awarded,
            deducted_reasons=deducted,
        )

    score = 5
    awarded.append(f"Readable {readme.get('file_name', 'README')} is present (+5).")

    word_count = readme.get('word_count') or 0
    if word_count >= 150:
        score += 4
        awarded.append(f'Substantive content depth ({word_count} words) (+4).')
    elif word_count >= 80:
        score += 3
        awarded.append(f'Moderate content length ({word_count} words) (+3).')
        deducted.append('README is under 150 words; expanding examples and context could add +1.')
    elif word_count >= 30:
        score += 2
        awarded.append(f'Brief README content ({word_count} words) (+2).')
        deducted.append('README is brief (under 80 words) (-2).')
    else:
        score += 1
        awarded.append(f'Minimal README text ({word_count} words) (+1).')
        deducted.append('README contains very little explanatory text (-3).')

    headings = readme.get('heading_count') or 0
    if headings >= 4:
        score += 3
        awarded.append(f'Well-structured with {headings} headings (+3).')
    elif headings >= 2:
        score += 2
        awarded.append(f'Basic heading structure ({headings} headings) (+2).')
        deducted.append('Adding clearer section headings could improve readability (-1).')
    elif headings == 1:
        score += 1
        awarded.append('Single heading detected (+1).')
        deducted.append('Only one heading detected; split content into dedicated sections (-2).')
    else:
        deducted.append('No section headings detected in README (-3).')

    sections = readme.get('sections', {})
    for sec_key, label, pts in (
        ('overview', 'Project Overview', 2),
        ('installation', 'Installation', 2),
        ('usage', 'Usage', 2),
    ):
        if sections.get(sec_key, {}).get('present'):
            score += pts
            awarded.append(f'{label} section detected (+{pts}).')
        else:
            deducted.append(f'{label} section not detected (-{pts}).')

    has_features = sections.get('features', {}).get('present', False)
    has_tech = sections.get('technologies', {}).get('present', False)
    if has_features and has_tech:
        score += 2
        awarded.append('Features and Technology Stack sections detected (+2).')
    elif has_features or has_tech:
        score += 1
        found_name = 'Features' if has_features else 'Technology Stack'
        missing_name = 'Technology Stack' if has_features else 'Features'
        awarded.append(f'{found_name} section detected (+1).')
        deducted.append(f'{missing_name} section not detected (-1).')
    else:
        deducted.append('Neither Features nor Technology Stack sections were detected (-2).')

    return _make_category(
        key='readme_quality',
        name='README Quality',
        score=score,
        max_score=max_score,
        status='Available',
        awarded_reasons=awarded,
        deducted_reasons=deducted,
    )


def _score_project_structure(structure: dict[str, Any]) -> dict[str, Any]:
    """Category 2: Project structure (20 points)."""
    max_score = 20
    awarded: list[str] = []
    deducted: list[str] = []
    missing_data: list[str] = []

    if not structure.get('available', False):
        missing_data.append(structure.get('note') or 'Repository file tree was unavailable.')
        return _make_category(
            key='project_structure',
            name='Project Structure',
            score=10,
            max_score=max_score,
            status='Unavailable',
            awarded_reasons=['Structure tree was unavailable; neutral baseline applied (+10).'],
            deducted_reasons=[],
            missing_data=missing_data,
        )

    score = 0
    project_type = structure.get('project_type', 'Other')
    components = structure.get('components', {})
    root_dirs = structure.get('root_directories', [])

    if project_type != 'Other':
        score += 4
        awarded.append(f'Clear technology stack identified ({project_type}) (+4).')
    else:
        score += 2
        awarded.append('Repository files detected, though primary stack is generic/unclassified (+2).')
        deducted.append('Project type could not be matched to a standard stack (-2).')

    if components.get('source_dirs', {}).get('present'):
        score += 5
        awarded.append('Organized source directories detected (+5).')
    elif root_dirs:
        score += 3
        awarded.append('Subdirectory layout detected (+3).')
        deducted.append('No standard source directory (such as src/ or package root) detected (-2).')
    else:
        score += 1
        awarded.append('Files reside at repository root (+1).')
        deducted.append('No subdirectories detected to separate source files (-4).')

    if components.get('gitignore', {}).get('present'):
        score += 4
        awarded.append('.gitignore is present (+4).')
    else:
        deducted.append('.gitignore is missing (-4).')

    if components.get('readme', {}).get('present'):
        score += 3
        awarded.append('README file located in repository structure (+3).')
    else:
        deducted.append('README file missing from repository structure (-3).')

    if len(root_dirs) >= 1:
        score += 4
        awarded.append(f'Modular directory separation ({len(root_dirs)} root directories) (+4).')
    else:
        score += 2
        awarded.append('Flat single-directory layout (+2).')
        deducted.append('Consider separating code, docs, or assets into subdirectories (-2).')

    return _make_category(
        key='project_structure',
        name='Project Structure',
        score=score,
        max_score=max_score,
        status='Available',
        awarded_reasons=awarded,
        deducted_reasons=deducted,
    )


def _score_dependency_management(
    structure: dict[str, Any],
    dependencies: dict[str, Any],
) -> dict[str, Any]:
    """Category 3: Dependency management (15 points)."""
    max_score = 15
    project_type = structure.get('project_type', 'Other')
    components = structure.get('components', {})
    has_manifest = components.get('dependency_manifests', {}).get('present', False)
    parsed_files = dependencies.get('parsed_files', [])
    parse_errors = dependencies.get('parse_errors', [])
    dep_items = dependencies.get('dependencies', [])
    skipped_files = dependencies.get('skipped_files', [])

    if project_type == 'HTML/CSS' and not has_manifest:
        return _make_category(
            key='dependency_management',
            name='Dependency Management',
            score=max_score,
            max_score=max_score,
            status='Available',
            awarded_reasons=[
                'Static HTML/CSS project detected; external package manifest is optional (+15).'
            ],
            deducted_reasons=[],
            applicable_note='Static HTML/CSS repositories are not penalized for lacking package manifests.',
        )

    if project_type == 'C/C++' and not has_manifest:
        # C/C++ commonly relies on CMakeLists.txt / Makefile rather than Python/JS/Java manifests
        has_cpp_build = any(
            'cmakelists' in p.lower() or 'makefile' in p.lower() or 'meson.build' in p.lower()
            for p in structure.get('important_files_found', [])
        )
        if has_cpp_build:
            return _make_category(
                key='dependency_management',
                name='Dependency Management',
                score=13,
                max_score=max_score,
                status='Available',
                awarded_reasons=[
                    'C/C++ build configuration detected (+13).'
                ],
                deducted_reasons=[
                    'No dedicated package lock/manifest parsed beyond build scripts (-2).'
                ],
                applicable_note='C/C++ projects use native build files (CMake/Make) rather than package.json or requirements.txt.',
            )

    if not structure.get('available', False):
        return _make_category(
            key='dependency_management',
            name='Dependency Management',
            score=8,
            max_score=max_score,
            status='Unavailable',
            awarded_reasons=['Manifest presence could not be inspected; neutral baseline applied (+8).'],
            deducted_reasons=[],
            missing_data=['Repository structure was unavailable to locate dependency manifests.'],
        )

    if not has_manifest:
        if project_type == 'Other':
            return _make_category(
                key='dependency_management',
                name='Dependency Management',
                score=10,
                max_score=max_score,
                status='Available',
                awarded_reasons=['No standard stack manifest required for unclassified project (+10).'],
                deducted_reasons=['No recognized dependency manifest detected (-5).'],
                applicable_note='Project type is unclassified; partial baseline applied instead of full penalty.',
            )
        return _make_category(
            key='dependency_management',
            name='Dependency Management',
            score=0,
            max_score=max_score,
            status='Available',
            awarded_reasons=[],
            deducted_reasons=[
                f'No dependency manifest detected for {project_type} project (-15).'
            ],
        )

    if not parsed_files and not parse_errors and skipped_files:
        return _make_category(
            key='dependency_management',
            name='Dependency Management',
            score=9,
            max_score=max_score,
            status='Unavailable',
            awarded_reasons=['Dependency manifest exists in repository (+7), neutral baseline for unreadable content (+2).'],
            deducted_reasons=[],
            missing_data=skipped_files,
        )

    score = 7
    awarded = ['Dependency manifest file(s) detected (+7).']
    deducted: list[str] = []

    if parsed_files and not parse_errors:
        score += 4
        awarded.append(f"Manifest(s) parsed cleanly ({', '.join(parsed_files)}) (+4).")
    elif parsed_files and parse_errors:
        score += 2
        awarded.append('At least one manifest parsed cleanly (+2).')
        deducted.append('One or more dependency files had syntax errors (-2).')
    else:
        deducted.append('Detected dependency manifest(s) could not be parsed due to syntax errors (-4).')

    if dep_items:
        pinned = sum(1 for item in dep_items if 'unspecified' not in item.get('version', '').lower())
        ratio = pinned / len(dep_items)
        if ratio >= 0.7:
            score += 4
            awarded.append(f'{pinned}/{len(dep_items)} dependencies specify version constraints (+4).')
        elif ratio >= 0.3:
            score += 3
            awarded.append(f'{pinned}/{len(dep_items)} dependencies specify version constraints (+3).')
            deducted.append('Some dependencies lack version constraints (-1).')
        else:
            score += 2
            awarded.append('Dependencies are declared, though most lack version pins (+2).')
            deducted.append('Pinning dependency versions improves build reproducibility (-2).')
    elif parsed_files:
        score += 2
        awarded.append('Valid manifest present with zero external runtime dependencies (+2).')
        deducted.append('No declared dependencies found inside manifest (-2).')

    return _make_category(
        key='dependency_management',
        name='Dependency Management',
        score=score,
        max_score=max_score,
        status='Available',
        awarded_reasons=awarded,
        deducted_reasons=deducted,
    )


def _score_repository_activity(activity: dict[str, Any]) -> dict[str, Any]:
    """Category 4: Repository activity (15 points)."""
    max_score = 15
    awarded: list[str] = []
    deducted: list[str] = []
    missing_data: list[str] = []

    commits_available = activity.get('commits_available', False)
    contributors_available = activity.get('contributors_available', False)
    commits_count = activity.get('commits_sampled_count')
    age_days = activity.get('latest_commit_age_days')
    contributors_count = activity.get('contributors_count')

    score = 0

    if not commits_available:
        score += 5
        awarded.append('Commit history unavailable via API; neutral baseline applied (+5).')
        missing_data.append(activity.get('activity_summary') or 'Commit history could not be retrieved.')
    elif commits_count == 0:
        deducted.append('Zero commits found on default branch (-10).')
    else:
        if age_days is not None and age_days <= 30:
            score += 7
            awarded.append(f'Recent commit activity ({age_days} day(s) ago) (+7).')
        elif age_days is not None and age_days <= 90:
            score += 6
            awarded.append(f'Commit activity within last 90 days ({age_days} day(s) ago) (+6).')
            deducted.append('No commits in the last 30 days (-1).')
        elif age_days is not None and age_days <= 180:
            score += 5
            awarded.append(f'Commit activity within last 6 months ({age_days} day(s) ago) (+5).')
            deducted.append('No commits in the last 90 days (-2).')
        elif age_days is not None and age_days <= 365:
            score += 3
            awarded.append(f'Commit activity within last year ({age_days} day(s) ago) (+3).')
            deducted.append('Low recent commit frequency over the past 6 months (-4).')
        elif age_days is not None:
            score += 2
            awarded.append(f'Older commit history ({age_days} day(s) ago; may reflect a stable release) (+2).')
            deducted.append('No commits in over 12 months (-5).')
        else:
            score += 4
            awarded.append('Commits present, though timestamp metadata was missing (+4).')
            missing_data.append('Commit date timestamps were unavailable.')

        if commits_count and commits_count >= 5:
            score += 3
            awarded.append(f'Substantive commit history sampled ({commits_count} recent commits) (+3).')
        elif commits_count:
            score += 2
            awarded.append(f'Limited commit history sampled ({commits_count} commit(s)) (+2).')
            deducted.append('Fewer than 5 commits sampled on default branch (-1).')

    if not contributors_available:
        score += 3
        awarded.append('Contributor list unavailable via API; neutral baseline applied (+3).')
        missing_data.append('Contributor count could not be retrieved from the GitHub API.')
    elif contributors_count is not None and contributors_count >= 3:
        score += 5
        label = f"{contributors_count}+" if activity.get('contributors_has_more') else str(contributors_count)
        awarded.append(f'Multiple contributors ({label}) (+5).')
    elif contributors_count == 2:
        score += 4
        awarded.append('Two contributors recorded (+4).')
        deducted.append('Small contributor base (2 contributors) (-1).')
    elif contributors_count == 1:
        score += 3
        awarded.append('Single maintainer recorded (+3).')
        deducted.append('Single contributor increases bus-factor risk (-2).')
    else:
        deducted.append('No contributor records returned (-5).')

    status = 'Available'
    if not commits_available and not contributors_available:
        status = 'Unavailable'
    elif missing_data:
        status = 'Partial'

    return _make_category(
        key='repository_activity',
        name='Repository Activity',
        score=score,
        max_score=max_score,
        status=status,
        awarded_reasons=awarded,
        deducted_reasons=deducted,
        missing_data=missing_data,
    )


def _score_documentation_and_config(
    metadata: dict[str, Any],
    readme: dict[str, Any],
    structure: dict[str, Any],
) -> dict[str, Any]:
    """Category 5: Documentation and configuration (15 points)."""
    max_score = 15
    awarded: list[str] = []
    deducted: list[str] = []
    missing_data: list[str] = []

    components = structure.get('components', {})
    sections = readme.get('sections', {})
    score = 0

    has_license = components.get('license', {}).get('present', False) or bool(metadata.get('license_name'))
    if has_license:
        score += 5
        awarded.append('Repository license is configured (+5).')
    else:
        deducted.append('No LICENSE file or GitHub license metadata detected (-5).')

    if not readme.get('available', False):
        score += 2
        awarded.append('README documentation sections unavailable via API; neutral baseline (+2).')
        missing_data.append('README contribution/license sections could not be inspected.')
    else:
        if sections.get('contribution', {}).get('present'):
            score += 3
            awarded.append('Contribution guidelines documented in README (+3).')
        else:
            deducted.append('Contribution guidelines not detected in README (-3).')

        if sections.get('license', {}).get('present') or has_license:
            score += 2
            awarded.append('License details documented or referenced (+2).')
        else:
            deducted.append('License section not documented in README (-2).')

    if metadata.get('description'):
        score += 2
        awarded.append('Repository description is provided (+2).')
    else:
        deducted.append('GitHub repository description is empty (-2).')

    has_config = components.get('config_files', {}).get('present', False)
    has_env_example = components.get('env_example', {}).get('present', False)
    has_docker = components.get('dockerfile', {}).get('present', False)
    cfg_signals = sum([bool(has_config), bool(has_env_example), bool(has_docker)])

    if cfg_signals >= 2:
        score += 3
        awarded.append('Project includes configuration, environment template, or container setup (+3).')
    elif cfg_signals == 1:
        score += 2
        awarded.append('Configuration or environment setup file detected (+2).')
        deducted.append('Adding linter/formatter config or .env.example would improve reproducibility (-1).')
    else:
        deducted.append('No linter, environment template (.env.example), or Docker config detected (-3).')

    return _make_category(
        key='documentation_config',
        name='Documentation & Configuration',
        score=score,
        max_score=max_score,
        status='Partial' if missing_data else 'Available',
        awarded_reasons=awarded,
        deducted_reasons=deducted,
        missing_data=missing_data,
    )


def _score_development_practices(structure: dict[str, Any]) -> dict[str, Any]:
    """Category 6: Development practices (15 points)."""
    max_score = 15
    if not structure.get('available', False):
        return _make_category(
            key='development_practices',
            name='Development Practices',
            score=8,
            max_score=max_score,
            status='Unavailable',
            awarded_reasons=['Testing and CI files could not be inspected; neutral baseline applied (+8).'],
            deducted_reasons=[],
            missing_data=['Repository tree unavailable for test and CI detection.'],
        )

    project_type = structure.get('project_type', 'Other')
    components = structure.get('components', {})
    has_tests = components.get('tests', {}).get('present', False)
    has_ci = components.get('ci_cd', {}).get('present', False)
    has_config = components.get('config_files', {}).get('present', False)
    has_docker = components.get('dockerfile', {}).get('present', False)

    if project_type == 'HTML/CSS' and not has_tests:
        score = 12 + (3 if has_ci else 0)
        awarded = ['Static HTML/CSS project detected; unit test suite is optional (+12).']
        deducted = []
        if has_ci:
            awarded.append('CI/CD workflow automation detected (+3).')
        else:
            deducted.append('No CI/CD deployment or validation workflow detected (-3).')
        return _make_category(
            key='development_practices',
            name='Development Practices',
            score=score,
            max_score=max_score,
            status='Available',
            awarded_reasons=awarded,
            deducted_reasons=deducted,
            applicable_note='Static HTML/CSS repositories are not penalized for lacking unit test directories.',
        )

    score = 0
    awarded: list[str] = []
    deducted: list[str] = []

    if has_tests:
        test_paths = components.get('tests', {}).get('paths', [])
        if len(test_paths) >= 2:
            score += 8
            awarded.append('Dedicated test directory and test files detected (+8).')
        else:
            score += 6
            awarded.append('Automated test artifact detected (+6).')
            deducted.append('Expanding test coverage across dedicated test files strengthens reliability (-2).')
    else:
        deducted.append('No test directory or test files detected (-8).')

    if has_ci:
        score += 5
        awarded.append('CI/CD workflow configuration detected (+5).')
    else:
        deducted.append('No CI/CD workflow configuration (such as GitHub Actions) detected (-5).')

    if has_config or has_docker:
        score += 2
        awarded.append('Code quality tooling or container reproducibility config detected (+2).')
    else:
        deducted.append('No linter/formatter or container configuration detected (-2).')

    return _make_category(
        key='development_practices',
        name='Development Practices',
        score=score,
        max_score=max_score,
        status='Available',
        awarded_reasons=awarded,
        deducted_reasons=deducted,
    )


def calculate_health_score(analysis: dict[str, Any]) -> dict[str, Any]:
    """Calculate the overall 0-100 health score and 6-category breakdown."""
    metadata = analysis.get('metadata', {})
    readme = analysis.get('readme', {})
    structure = analysis.get('structure', {})
    dependencies = analysis.get('dependencies', {})
    activity = analysis.get('activity', {})

    categories = [
        _score_readme_quality(readme, structure),
        _score_project_structure(structure),
        _score_dependency_management(structure, dependencies),
        _score_repository_activity(activity),
        _score_documentation_and_config(metadata, readme, structure),
        _score_development_practices(structure),
    ]

    overall_score = sum(cat['score'] for cat in categories)
    max_total = sum(cat['max_score'] for cat in categories)
    classification = classify_health_score(overall_score)

    missing_data_items: list[str] = []
    for cat in categories:
        for item in cat['missing_data']:
            if item not in missing_data_items:
                missing_data_items.append(item)

    return {
        'overall_score': overall_score,
        'max_score': max_total,
        'classification': classification['label'],
        'badge_class': classification['badge_class'],
        'ring_color': classification['ring_color'],
        'classification_summary': classification['summary'],
        'categories': categories,
        'missing_data_items': missing_data_items,
        'has_missing_data': bool(missing_data_items),
        'disclaimer': (
            'This score summarizes observable repository documentation, structure, dependency files, '
            'and activity signals. It is not an industry certification or automated security audit.'
        ),
    }
