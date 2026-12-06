from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserCreationForm

from .models import Delegation, Role, RoleAssignment, RoleGrant, User


class UserCreateForm(UserCreationForm):
    """OTP is delivered to this email, so it is mandatory and unique."""

    email = forms.EmailField(required=True, help_text="Sign-in email. The verification code (OTP) is sent here.")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "first_name", "last_name", "org")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("A user with this email already exists.")
        return email


class AssignmentInline(admin.TabularInline):
    model = RoleAssignment
    fk_name = "user"
    extra = 0
    fields = ["role", "entity", "all_projects", "valid_from", "valid_to", "amount_ceiling"]


@admin.register(User)
class BsUserAdmin(UserAdmin):
    add_form = UserCreateForm
    add_fieldsets = ((None, {"classes": ("wide",), "fields": (
        "username", "email", "first_name", "last_name", "org", "password1", "password2")}),)
    fieldsets = UserAdmin.fieldsets + (("BridgeLink", {"fields": ("org", "mobile", "preferred_language",
                                                                 "mfa_required", "party_type", "party_id")}),)
    list_display = ["username", "email", "first_name", "last_name", "org", "is_active", "last_login"]
    search_fields = ["username", "email", "first_name", "last_name"]
    inlines = [AssignmentInline]


class GrantInline(admin.TabularInline):
    model = RoleGrant
    extra = 0


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "is_privileged", "is_external"]
    inlines = [GrantInline]


@admin.register(RoleAssignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ["user", "role", "entity", "all_projects", "valid_from", "valid_to", "amount_ceiling"]
    filter_horizontal = ["projects", "sites"]


admin.site.register(Delegation, list_display=["original", "delegate", "valid_from", "valid_to"])
