"""config/urls.py가 api/projects/ 아래에 붙인다. 준비 중(503) 경로보다 앞에 있어야 한다."""

from django.urls import path

from . import views

urlpatterns = [
    path("<uuid:project_id>/notes/", views.NoteListView.as_view()),
    path("<uuid:project_id>/note-folders/", views.FolderListView.as_view()),
    path("<uuid:project_id>/experiments/<uuid:experiment_id>/", views.ExperimentView.as_view()),
    path("<uuid:project_id>/ab-tests/", views.AbTestListView.as_view()),
    path("<uuid:project_id>/ab-tests/<int:ab_id>/", views.AbTestView.as_view()),
]
