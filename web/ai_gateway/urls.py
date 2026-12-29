from django.urls import path

from .views import ProjectAiRunsView, ProjectChatMessagesView

urlpatterns = [
    path("projects/<uuid:project_id>/ai-runs/", ProjectAiRunsView.as_view()),
    path("projects/<uuid:project_id>/chat-messages/", ProjectChatMessagesView.as_view()),
]
