import pytest

from app.auth import resolve_principal
from app.config import Settings
from app.contracts import Principal
from app.errors import DomainError
from app.knowledge import read_source

KEY = "k" * 40
KEYS = {KEY: Principal(tenant_id="learning-lab", caller_id="eng", role="operator")}


def test_known_key_resolves_to_its_principal():
    assert resolve_principal(KEYS, KEY).tenant_id == "learning-lab"


@pytest.mark.parametrize("presented", [None, "", "wrong-" + "k" * 40])
def test_missing_or_unknown_key_is_rejected(presented):
    with pytest.raises(DomainError) as caught:
        resolve_principal(KEYS, presented)
    assert caught.value.status == 401


def test_short_keys_are_refused_at_configuration_time(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x@y/z")
    monkeypatch.setenv("AUTH_KEYS", '{"short": {"tenant_id": "learning-lab", "caller_id": "a", "role": "viewer"}}')
    with pytest.raises(ValueError):
        Settings.from_env()


@pytest.mark.parametrize("module", ["../config", "config", "main.py", "queue/../config"])
def test_only_allowlisted_modules_are_served(module):
    with pytest.raises(DomainError) as caught:
        read_source(module)
    assert caught.value.code == "SOURCE_NOT_ALLOWED"


def test_allowlisted_module_returns_its_source():
    path, text = read_source("lifecycle")
    assert path == "lifecycle.py"
    assert "TRANSITIONS" in text
