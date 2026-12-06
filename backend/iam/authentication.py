from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken


class ScopedJWTAuthentication(JWTAuthentication):
    """Identity changes and privileged grants immediately invalidate previous access tokens."""
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if validated_token.get("sv", 1) != user.security_version:
            raise InvalidToken("Account security changed. Please sign in again.")
        return user
