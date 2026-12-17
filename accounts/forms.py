from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import UserProfile


class RegisterForm(UserCreationForm):
    email = forms.EmailField(label="Work email", help_text="Used for sign-in and password reset.")
    first_name = forms.CharField(label="Your name", max_length=60)
    company_name = forms.CharField(label="Company (optional)", max_length=120, required=False)

    class Meta:
        model = User
        fields = ("first_name", "email", "company_name", "password1", "password2")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(username__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists. Sign in instead.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["email"]
        user.email = self.cleaned_data["email"]
        user.first_name = self.cleaned_data["first_name"]
        if commit:
            user.save()
            user.profile.company_name = self.cleaned_data.get("company_name", "")
            user.profile.save()
        return user


class ProfileForm(forms.ModelForm):
    first_name = forms.CharField(label="Name", max_length=60)
    email = forms.EmailField(label="Email")

    class Meta:
        model = UserProfile
        fields = ("company_name", "job_title", "timezone")

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.user = user
        if user:
            self.fields["first_name"].initial = user.first_name
            self.fields["email"].initial = user.email
        self.order_fields(["first_name", "email", "company_name", "job_title", "timezone"])

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("That email belongs to another account.")
        return email

    def save(self, commit=True):
        prof = super().save(commit=commit)
        self.user.first_name = self.cleaned_data["first_name"]
        self.user.email = self.cleaned_data["email"]
        self.user.username = self.cleaned_data["email"]
        self.user.save()
        return prof


class DeleteAccountForm(forms.Form):
    confirm = forms.CharField(label="Type DELETE to confirm")
    password = forms.CharField(widget=forms.PasswordInput, label="Current password")

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.user = user

    def clean_confirm(self):
        if self.cleaned_data["confirm"].strip() != "DELETE":
            raise forms.ValidationError("Type the word DELETE exactly as shown.")
        return "DELETE"

    def clean_password(self):
        if not self.user.check_password(self.cleaned_data["password"]):
            raise forms.ValidationError("That password is not correct.")
        return self.cleaned_data["password"]
