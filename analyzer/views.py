import logging

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from .analyzer import analyze_repository
from .github_api import GitHubAPIError
from .models import RepositoryAnalysis, deserialize_report_from_storage

logger = logging.getLogger(__name__)


def home(request):
    """Render the RepoSentry landing page and process repository analysis requests."""
    submitted_url = ''
    form_error = ''

    if request.method == 'POST':
        submitted_url = request.POST.get('repo_url', '').strip()
        try:
            report = analyze_repository(submitted_url)
            record = RepositoryAnalysis.save_from_report(report)
            return redirect('analyzer:report_detail', pk=record.pk)
        except GitHubAPIError as exc:
            form_error = exc.message
        except Exception:
            logger.exception('Unexpected error during repository analysis.')
            form_error = (
                'An unexpected error occurred while inspecting the repository. Please try again.'
            )

    recent_analyses = RepositoryAnalysis.objects.all()[:6]
    return render(
        request,
        'home.html',
        {
            'submitted_url': submitted_url,
            'form_error': form_error,
            'recent_analyses': recent_analyses,
        },
    )


def report_detail(request, pk: int):
    """Render a persisted repository health report from analysis history."""
    record = get_object_or_404(RepositoryAnalysis, pk=pk)
    report = deserialize_report_from_storage(record.report_data)
    recent_analyses = RepositoryAnalysis.objects.exclude(pk=record.pk)[:5]
    return render(
        request,
        'report.html',
        {
            'report': report,
            'analysis_record': record,
            'submitted_url': record.repository_url,
            'recent_analyses': recent_analyses,
        },
    )


def history(request):
    """List previously analyzed repositories with optional search filtering."""
    search_query = request.GET.get('q', '').strip()
    queryset = RepositoryAnalysis.objects.all()
    if search_query:
        queryset = queryset.filter(
            Q(full_name__icontains=search_query)
            | Q(owner__icontains=search_query)
            | Q(primary_language__icontains=search_query)
            | Q(project_type__icontains=search_query)
        )

    return render(
        request,
        'history.html',
        {
            'analyses': queryset,
            'search_query': search_query,
            'total_count': RepositoryAnalysis.objects.count(),
        },
    )


def delete_history(request, pk: int):
    """Confirm and delete a persisted repository analysis record."""
    record = get_object_or_404(RepositoryAnalysis, pk=pk)
    if request.method == 'POST':
        repo_name = record.full_name
        record.delete()
        messages.success(request, f'Removed {repo_name} from analysis history.')
        return redirect('analyzer:history')

    return render(
        request,
        'confirm_delete.html',
        {'record': record},
    )
