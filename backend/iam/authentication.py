from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken


ALLOWED_DURING_TEMP = ('/me', '/me/password', '/auth/logout', '/auth/refresh', '/contexts', '/me/profile', '/health', '/app-config')


class ScopedJWTAuthentication(JWTAuthentication):
    """Identity changes and privileged grants immediately invalidate previous access tokens."""
    def authenticate(self, request):
        from core.app_config import gate
        result = super().authenticate(request)
        gate(request, result[0] if result else None)  # MB-ADMIN: admin-controlled Android app gate (no-op for the web)
        if result and result[0].must_change_password and request.path.rstrip('/').split('/api/v1', 1)[-1] not in ALLOWED_DURING_TEMP:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied({'code': 'PASSWORD_CHANGE_REQUIRED', 'message': 'Set your own password to continue.'})
        return result

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if validated_token.get("sv", 1) != user.security_version:
            raise InvalidToken("Account security changed. Please sign in again.")
        return user
