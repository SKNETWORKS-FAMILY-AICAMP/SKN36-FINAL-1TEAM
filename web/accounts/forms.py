from django import forms
from django.contrib.auth.forms import BaseUserCreationForm
from market.catalog import COUNTRIES

from .models import User


class SignupForm(BaseUserCreationForm):
    export_country = forms.ChoiceField(
        label="관심 수출 국가", required=False, choices=[("", "미정"), *COUNTRIES.items()]
    )

    class Meta:
        model = User
        fields = ["name", "email", "brand", "export_country", "stage"]

    def clean_email(self):
        email = User.objects.normalize_email(self.cleaned_data["email"])
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("이미 가입한 이메일이에요. 로그인해 주세요.")
        return email
