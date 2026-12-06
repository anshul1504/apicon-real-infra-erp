from django.core.management.base import BaseCommand, CommandError

from iam.models import User


class Command(BaseCommand):
    help = "Set a user's login email (OTP is delivered here). Usage: set_user_email <username> <email>"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("email")

    def handle(self, username, email, **_):
        u = User.objects.filter(username=username).first()
        if not u:
            raise CommandError(f"No user {username}")
        if User.objects.filter(email__iexact=email).exclude(pk=u.pk).exists():
            raise CommandError("Email already used by another user")
        u.email = email.lower()
        u.save(update_fields=["email"])
        self.stdout.write(self.style.SUCCESS(f"{username} → {u.email}"))
