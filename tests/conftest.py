import pytest


@pytest.fixture(autouse=True)
def isolated_config(tmp_path_factory, monkeypatch):
    """Never read or write the user's real ~/.config/honux-commander."""
    cfg = tmp_path_factory.mktemp("config")
    monkeypatch.setenv("HC_CONFIG_DIR", str(cfg))
    return cfg
