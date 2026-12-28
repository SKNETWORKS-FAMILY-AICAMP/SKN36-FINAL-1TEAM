from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class MemberAdmin(UserAdmin):
    ordering = ["-date_joined"]
    list_display = ["email", "name", "brand", "stage", "is_staff"]
    search_fields = ["email", "name", "brand"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("회원 정보", {"fields": ["name", "brand", "export_country", "stage"]}),
        (
            "권한",
            {"fields": ["is_active", "is_staff", "is_superuser", "groups", "user_permissions"]},
        ),
    ]
    add_fieldsets = [
        (None, {"fields": ["email", "name", "usable_password", "password1", "password2"]})
    ]
