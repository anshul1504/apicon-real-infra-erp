import os

os.environ.setdefault("DEMO_PASSWORD", "Demo@123")  # test-only demo password
import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from iam.models import User


@pytest.fixture
def seeded(db):
    call_command("seed_demo", no_demo_transactions=True)


@pytest.fixture
def client_for(seeded):
    def make(username):
        c = APIClient()
        c.force_authenticate(User.objects.get(username=username))
        return c
    return make
