"""Rule-based README documentation analyzer for RepoSentry."""

from __future__ import annotations

import re
from typing import Any

SECTION_PATTERNS: dict[str, tuple[str, re.Pattern[str]]] = {
    'overview': (
        'Project Overview',
        re.compile(
            r'\b(overview|about|introduction|summary|description|what is|motivation|background)\b',
            re.IGNORECASE,
        ),
    ),
    'installation': (
        'Installation',
        re.compile(
            r'\b(install|installation|setup|set up|getting started|quickstart|quick start|prerequisites)\b',
            re.IGNORECASE,
        ),
    ),
    'usage': (
        'Usage',
        re.compile(
            r'\b(usage|how to use|examples?|running|run locally|cli|commands?|api reference|documentation)\b',
            re.IGNORECASE,
        ),
    ),
    'features': (
        'Features',
        re.compile(
            r'\b(features?|capabilities|highlights|why use|what it does)\b',
            re.IGNORECASE,
        ),
    ),
    'technologies': (
        'Technology Stack',
        re.compile(
            r'\b(tech(?:nology|nologies)?|stack|built with|architecture|requirements|dependencies|tools)\b',
            re.IGNORECASE,
        ),
    ),
    'contribution': (
        'Contribution Guidelines',
        re.compile(
            r'\b(contribut(?:e|ing|ion)|pull requests?|development|code of conduct)\b',
            re.IGNORECASE,
        ),
    ),
    'license': (
        'License Information',
        re.compile(
            r'\b(licen[cs]e|licensing|copyright)\b',
            re.IGNORECASE,
        ),
    ),
}

ATX_HEADING_RE = re.compile(r'^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$')
RST_OR_SETEXT_UNDERLINE_RE = re.compile(r'^([=\-~^`#*+_])\1{2,}\s*$')
HTML_HEADING_RE = re.compile(r'<h[1-6][^>]*>(.*?)</h[1-6]>', re.IGNORECASE | re.DOTALL)
HTML_TAG_STRIP_RE = re.compile(r'<[^>]+>')
CODE_FENCE_RE = re.compile(r'^\s*(```|~~~)')


def _extract_headings(text: str) -> list[str]:
    """Extract headings from Markdown, reStructuredText, and basic HTML README files."""
    headings: list[str] = []
    lines = text.splitlines()
    in_code_fence = False

    for idx, line in enumerate(lines):
        if CODE_FENCE_RE.match(line):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue

        atx_match = ATX_HEADING_RE.match(line)
        if atx_match:
            headings.append(atx_match.group(2).strip())
            continue

        if idx > 0 and RST_OR_SETEXT_UNDERLINE_RE.match(line.strip()):
            prev_line = lines[idx - 1].strip()
            if prev_line and not RST_OR_SETEXT_UNDERLINE_RE.match(prev_line):
                headings.append(prev_line)

    for html_match in HTML_HEADING_RE.finditer(text):
        cleaned = HTML_TAG_STRIP_RE.sub('', html_match.group(1)).strip()
        if cleaned:
            headings.append(cleaned)

    return headings


def _count_words(text: str) -> int:
    """Estimate readable word count while stripping common punctuation noise."""
    return len(re.findall(r'[A-Za-z0-9_]+(?:[\'-][A-Za-z0-9_]+)*', text))


def analyze_readme(readme_data: dict[str, Any] | None) -> dict[str, Any]:
    """Analyze retrieved README metadata and text content without claiming technical accuracy."""
    if not readme_data or not readme_data.get('available', False):
        return {
            'available': False,
            'exists': False,
            'file_name': None,
            'file_path': None,
            'html_url': None,
            'file_size_bytes': None,
            'word_count': None,
            'heading_count': None,
            'is_empty': False,
            'is_binary': False,
            'too_large': False,
            'sections': {key: {'label': label, 'present': False} for key, (label, _) in SECTION_PATTERNS.items()},
            'sections_detected_count': 0,
            'sections_total': len(SECTION_PATTERNS),
            'coverage_percent': 0,
            'positive_findings': [],
            'improvement_areas': [],
            'note': (readme_data or {}).get('note') or 'README information could not be retrieved.',
        }

    if not readme_data.get('exists'):
        return {
            'available': True,
            'exists': False,
            'file_name': None,
            'file_path': None,
            'html_url': None,
            'file_size_bytes': 0,
            'word_count': 0,
            'heading_count': 0,
            'is_empty': False,
            'is_binary': False,
            'too_large': False,
            'sections': {key: {'label': label, 'present': False} for key, (label, _) in SECTION_PATTERNS.items()},
            'sections_detected_count': 0,
            'sections_total': len(SECTION_PATTERNS),
            'coverage_percent': 0,
            'positive_findings': [],
            'improvement_areas': [
                'README file is missing. Add a README explaining what the project does and how to run it.'
            ],
            'note': readme_data.get('note'),
        }

    file_name = readme_data.get('name') or 'README'
    file_path = readme_data.get('path') or file_name
    size_bytes = readme_data.get('size')
    html_url = readme_data.get('html_url')

    if readme_data.get('is_binary'):
        return {
            'available': True,
            'exists': True,
            'file_name': file_name,
            'file_path': file_path,
            'html_url': html_url,
            'file_size_bytes': size_bytes,
            'word_count': None,
            'heading_count': None,
            'is_empty': False,
            'is_binary': True,
            'too_large': False,
            'sections': {key: {'label': label, 'present': False} for key, (label, _) in SECTION_PATTERNS.items()},
            'sections_detected_count': 0,
            'sections_total': len(SECTION_PATTERNS),
            'coverage_percent': 0,
            'positive_findings': [f'README file found ({file_name}).'],
            'improvement_areas': [
                f'{file_name} contains binary or non-UTF-8 content and could not be analyzed as documentation.'
            ],
            'note': readme_data.get('note'),
        }

    if readme_data.get('too_large'):
        return {
            'available': True,
            'exists': True,
            'file_name': file_name,
            'file_path': file_path,
            'html_url': html_url,
            'file_size_bytes': size_bytes,
            'word_count': None,
            'heading_count': None,
            'is_empty': False,
            'is_binary': False,
            'too_large': True,
            'sections': {key: {'label': label, 'present': False} for key, (label, _) in SECTION_PATTERNS.items()},
            'sections_detected_count': 0,
            'sections_total': len(SECTION_PATTERNS),
            'coverage_percent': 0,
            'positive_findings': [f'README file found ({file_name}).'],
            'improvement_areas': [
                f'{file_name} exceeds the safe inspection size limit; section details were not parsed.'
            ],
            'note': readme_data.get('note'),
        }

    content = readme_data.get('content') or ''
    if not content.strip():
        return {
            'available': True,
            'exists': True,
            'file_name': file_name,
            'file_path': file_path,
            'html_url': html_url,
            'file_size_bytes': size_bytes if size_bytes is not None else 0,
            'word_count': 0,
            'heading_count': 0,
            'is_empty': True,
            'is_binary': False,
            'too_large': False,
            'sections': {key: {'label': label, 'present': False} for key, (label, _) in SECTION_PATTERNS.items()},
            'sections_detected_count': 0,
            'sections_total': len(SECTION_PATTERNS),
            'coverage_percent': 0,
            'positive_findings': [f'README file exists ({file_name}), though it is currently empty.'],
            'improvement_areas': [
                f'{file_name} is empty. Add an overview, installation steps, and usage examples.'
            ],
            'note': 'README file exists but contains no readable text.',
        }

    word_count = _count_words(content)
    headings = _extract_headings(content)
    heading_count = len(headings)
    headings_blob = '\n'.join(headings)

    # Check headings primarily; also check opening lines for project overview prose
    intro_lines = '\n'.join(content.splitlines()[:12])
    sections: dict[str, dict[str, Any]] = {}

    for key, (label, pattern) in SECTION_PATTERNS.items():
        present = bool(pattern.search(headings_blob))
        if not present and key == 'overview':
            # Many concise READMEs lead with a title + descriptive paragraph without an "Overview" heading.
            if heading_count >= 1 and word_count >= 40 and len(intro_lines.strip()) >= 60:
                present = True
        if not present and key == 'license':
            # Match explicit standalone "License" references in short READMEs.
            if re.search(r'(?im)^\s*(?:#+|>|\*|-)?\s*licen[cs]e\b', content):
                present = True
        sections[key] = {'label': label, 'present': present}

    detected_count = sum(1 for item in sections.values() if item['present'])
    total_sections = len(SECTION_PATTERNS)
    coverage_percent = round((detected_count / total_sections) * 100)

    positive_findings: list[str] = [f'README file present ({file_name}).']
    improvement_areas: list[str] = []

    if word_count >= 150:
        positive_findings.append(f'README contains substantive text ({word_count} words, {heading_count} headings).')
    elif word_count < 80:
        improvement_areas.append(
            f'README documentation is brief ({word_count} words) and could be improved with more detail.'
        )

    if heading_count == 0:
        improvement_areas.append('No section headings were detected in README; structured headings improve readability.')

    if sections['overview']['present']:
        positive_findings.append('Project overview available in README.')
    else:
        improvement_areas.append('Project overview section not clearly detected in README.')

    if sections['installation']['present']:
        positive_findings.append('Installation instructions section detected.')
    else:
        improvement_areas.append('Installation instructions missing from README.')

    if sections['usage']['present']:
        positive_findings.append('Usage documentation section detected.')
    else:
        improvement_areas.append('Usage documentation missing from README.')

    if sections['features']['present']:
        positive_findings.append('Features section detected.')
    else:
        improvement_areas.append('Features section missing from README.')

    if not sections['technologies']['present']:
        improvement_areas.append('Technology stack or architecture section not detected in README.')

    if sections['contribution']['present']:
        positive_findings.append('Contribution guidelines section detected.')
    else:
        improvement_areas.append('Contribution guidelines section missing from README.')

    if sections['license']['present']:
        positive_findings.append('License information referenced in README.')

    return {
        'available': True,
        'exists': True,
        'file_name': file_name,
        'file_path': file_path,
        'html_url': html_url,
        'file_size_bytes': size_bytes if size_bytes is not None else len(content.encode('utf-8')),
        'word_count': word_count,
        'heading_count': heading_count,
        'is_empty': False,
        'is_binary': False,
        'too_large': False,
        'sections': sections,
        'sections_detected_count': detected_count,
        'sections_total': total_sections,
        'coverage_percent': coverage_percent,
        'positive_findings': positive_findings,
        'improvement_areas': improvement_areas,
        'note': 'Section detection checks structural headings and keywords; it does not verify technical accuracy.',
    }
