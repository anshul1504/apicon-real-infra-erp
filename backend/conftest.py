import os

if not os.environ.get("DEMO_PASSWORD"):
    os.environ.pop("DEMO_PASSWORD", None)  # Compose may provide an empty optional value.
os.environ.setdefault("DEMO_PASSWORD", "Demo@123")  # test-only demo password
import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from iam.models import User


@pytest.fixture(autouse=True)
def _manual_indents(settings):
    """Most procurement tests raise indents by hand; the live auto-indent on request approval is tested on its own."""
    settings.AUTO_INDENT_ON_MR_APPROVAL = False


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


def pytest_collection_modifyitems(config, items):
    """CI sharding: CI_SHARD="i/n" keeps the test files whose stable hash falls in shard i of n."""
    shard = os.environ.get("CI_SHARD", "")
    if "/" not in shard: return
    import zlib
    i, n = (int(x) for x in shard.split("/"))
    keep, drop = [], []
    for item in items:
        (keep if zlib.crc32(item.nodeid.split("::")[0].encode()) % n == i else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
