from app.core.config import get_settings, load_env_file


def test_load_env_file_sets_defaults_without_overwriting(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# Comment line\n"
        "\n"
        "MODEL_PROVIDER=openai_compatible\n"
        'MODEL_NAME="auto"\n'
        "OPENAI_BASE_URL='https://api.hcnsec.cn/v1'\n",
        encoding="utf-8",
    )

    monkeypatch.delenv("MODEL_PROVIDER", raising=False)
    monkeypatch.setenv("MODEL_NAME", "explicit-override")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)

    loaded = load_env_file(env_file)

    assert loaded["MODEL_PROVIDER"] == "openai_compatible"
    assert loaded["MODEL_NAME"] == "auto"
    assert loaded["OPENAI_BASE_URL"] == "https://api.hcnsec.cn/v1"

    import os

    assert os.environ["MODEL_PROVIDER"] == "openai_compatible"
    assert os.environ["MODEL_NAME"] == "explicit-override"
    assert os.environ["OPENAI_BASE_URL"] == "https://api.hcnsec.cn/v1"


def test_load_env_file_missing_returns_empty(tmp_path):
    assert load_env_file(tmp_path / "missing.env") == {}


def test_get_settings_loads_env_before_constructing_settings(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=staging\nDEBUG=false\n", encoding="utf-8")

    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("DEBUG", raising=False)

    loaded_settings = get_settings(load_env=True, env_path=env_file)
    assert loaded_settings.environment == "staging"
    assert loaded_settings.debug is False
