from django.urls import path

from . import views

app_name = 'analyzer'

urlpatterns = [
    path('', views.home, name='home'),
    path('report/<int:pk>/', views.report_detail, name='report_detail'),
    path('history/', views.history, name='history'),
    path('history/<int:pk>/delete/', views.delete_history, name='delete_history'),
]
