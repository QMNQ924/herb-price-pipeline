import pytest

from herb_price_pipeline.database.settings import DatabaseSettings, SettingsError


def _set_valid_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MYSQL_HOST", "mysql")
    monkeypatch.setenv("MYSQL_PORT", "3306")
    monkeypatch.setenv("MYSQL_DATABASE", "herb_market")
    monkeypatch.setenv("MYSQL_USER", "herb_app")
    monkeypatch.setenv("MYSQL_PASSWORD", "secret")


def test_database_settings_require_password(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_valid_environment(monkeypatch)
    monkeypatch.delenv("MYSQL_PASSWORD", raising=False)

    with pytest.raises(SettingsError, match="MYSQL_PASSWORD"):
        DatabaseSettings.from_env()


def test_database_settings_reject_root_application_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_environment(monkeypatch)
    monkeypatch.setenv("MYSQL_USER", "root")

    with pytest.raises(SettingsError, match="root"):
        DatabaseSettings.from_env()


def test_database_settings_reject_invalid_port(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_valid_environment(monkeypatch)
    monkeypatch.setenv("MYSQL_PORT", "70000")

    with pytest.raises(SettingsError, match="MYSQL_PORT"):
        DatabaseSettings.from_env()


def test_database_settings_reject_invalid_identifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_environment(monkeypatch)
    monkeypatch.setenv("MYSQL_DATABASE", "herb-market")

    with pytest.raises(SettingsError, match="MYSQL_DATABASE"):
        DatabaseSettings.from_env()


def test_database_url_encodes_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_valid_environment(monkeypatch)
    monkeypatch.setenv("MYSQL_PASSWORD", "p@ss/word")

    settings = DatabaseSettings.from_env()

    assert settings.url.render_as_string(hide_password=False) == (
        "mysql+pymysql://herb_app:p%40ss%2Fword@mysql:3306/herb_market?charset=utf8mb4"
    )
