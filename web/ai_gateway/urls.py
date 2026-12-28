from django.urls import path

from .views import ProjectAiRunsView

urlpatterns = [path("projects/<uuid:project_id>/ai-runs/", ProjectAiRunsView.as_view())]
