"""Часовой пояс объекта можно прочитать без настроек подключения к БД."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class TimezoneSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_tz: str = "Europe/Moscow"
