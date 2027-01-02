from django.urls import path

from . import api, regulations

urlpatterns = [
    path("", api.ProjectListView.as_view()),
    path("<uuid:project_id>/", api.ProjectDetailView.as_view()),
    path("<uuid:project_id>/conditions/", api.ConditionsView.as_view()),
    path("<uuid:project_id>/bench/", api.BenchView.as_view()),
    path("<uuid:project_id>/chat-messages/", api.ChatMessageView.as_view()),
    path("<uuid:project_id>/ai-runs/", api.AiRunView.as_view()),
    path("<uuid:project_id>/regulations/", regulations.RegulationView.as_view()),
]
