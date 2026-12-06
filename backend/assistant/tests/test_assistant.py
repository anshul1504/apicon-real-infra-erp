from types import SimpleNamespace as NS
from unittest import mock

import pytest
from django.core.cache import cache

from assistant import gateway, tools
from iam.models import User
from procurement.tests.test_material_request import _create  # reuse the MR fixture helper

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _no_key(settings):
    settings.ANTHROPIC_API_KEY = ""
    cache.clear()


def test_offline_answers_from_knowledge_base(seeded, client_for):
    r = client_for("eng.sky").post("/api/v1/assistant/chat",
                                   {"messages": [{"role": "user", "content": "How do I raise a material request?"}]},
                                   format="json")
    assert r.status_code == 200 and r.data["provider"] == "offline"
    assert "/procurement/material-requests/new" in r.data["reply"]


def test_tools_respect_rbac_scope(seeded, client_for):
    _create(client_for("eng.sky"))  # SKY request
    eng_sky, eng_met = User.objects.get(username="eng.sky"), User.objects.get(username="eng.met")
    assert tools.run(eng_sky, "search_material_requests", {})["count"] == 1
    assert tools.run(eng_met, "search_material_requests", {})["count"] == 0  # other project: invisible
    sky_projects = {p["code"] for e in tools.run(eng_sky, "list_my_projects", {}) for p in e["projects"]}
    assert "MET" not in sky_projects


def test_claude_tool_loop(seeded, settings):
    """Gateway runs the requested tool as the user and returns Claude's final text."""
    settings.ANTHROPIC_API_KEY = "test-key"
    user = User.objects.get(username="pm.sky")
    first = NS(stop_reason="tool_use", content=[NS(type="tool_use", id="t1", name="list_my_approvals", input={})])
    final = NS(stop_reason="end_turn", content=[NS(type="text", text="Nothing is waiting for you.")])
    fake = mock.MagicMock()
    fake.beta.messages.create.side_effect = [first, final]
    with mock.patch("anthropic.Anthropic", return_value=fake):
        out = gateway.reply(user, [{"role": "user", "content": "kya approve karna hai?"}])
    assert out == {"reply": "Nothing is waiting for you.", "provider": "claude", "toolsUsed": ["list_my_approvals"]}
    second_call = fake.beta.messages.create.call_args_list[1].kwargs
    assert second_call["messages"][-1]["content"][0]["tool_use_id"] == "t1"  # result returned to the model
    assert second_call["system"][0]["cache_control"] == {"type": "ephemeral"}  # knowledge prefix cached


def test_claude_failure_falls_back_offline(seeded, settings):
    settings.ANTHROPIC_API_KEY = "test-key"
    with mock.patch("anthropic.Anthropic", side_effect=RuntimeError("network")):
        out = gateway.reply(User.objects.get(username="eng.sky"), [{"role": "user", "content": "approvals pending?"}])
    assert out["provider"] == "offline"
