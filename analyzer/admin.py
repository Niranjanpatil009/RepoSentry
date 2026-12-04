from django.contrib import admin

from .models import RepositoryAnalysis


@admin.register(RepositoryAnalysis)
class RepositoryAnalysisAdmin(admin.ModelAdmin):
    list_display = (
        'full_name',
        'project_type',
        'health_score',
        'classification',
        'analyzed_at',
    )
    list_filter = ('classification', 'project_type')
    search_fields = ('full_name', 'owner', 'repository_name', 'primary_language')
    readonly_fields = ('analyzed_at',)
