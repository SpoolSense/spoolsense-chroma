"""Host-only printer connection settings."""

import json
import os
import re
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)

MAX_SETTINGS_BYTES = 256 * 1024
MAX_CONNECTIONS = 16
MAX_TRAYS = 32
PrinterProvider = Literal["home_assistant", "middleware"]


class PrinterSettingsError(ValueError):
    pass


class PrinterConnection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    name: str = Field(max_length=120)
    provider: PrinterProvider
    url: str = Field(max_length=2048)
    entities: tuple[str, ...] = Field(default=(), max_length=MAX_TRAYS)
    token: str | None = Field(default=None, max_length=4096, repr=False)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(character) < 32 for character in value):
            raise ValueError("Enter a printer name.")
        return value

    @field_validator("url")
    @classmethod
    def clean_url(cls, value: str) -> str:
        url = value.strip()
        try:
            parsed = httpx.URL(url)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.host
                or parsed.userinfo
                or any(c in url for c in "?#\\")
                or any(c.isspace() or ord(c) < 32 for c in url)
            ):
                raise ValueError
        except (ValueError, httpx.InvalidURL):
            raise ValueError(
                "Enter an HTTP(S) service URL without credentials or a query."
            ) from None
        normalized = str(parsed).rstrip("/")
        if len(normalized) > 2048:
            raise ValueError("The normalized service URL exceeds 2048 characters.")
        return normalized

    @field_validator("entities")
    @classmethod
    def validate_entities(cls, entities: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(entities)) != len(entities) or any(
            not re.fullmatch(r"sensor\.[a-z0-9_]{1,248}", entity) for entity in entities
        ):
            raise ValueError("Enter each tray sensor entity ID once in physical order.")
        return entities

    @field_validator("token")
    @classmethod
    def validate_token(cls, token: str | None) -> str | None:
        if token and not re.fullmatch(r"[\x21-\x7e]+", token):
            raise ValueError("Invalid Home Assistant bearer token.")
        return token or None

    @model_validator(mode="after")
    def validate_provider(self):
        if self.provider == "home_assistant" and not self.entities:
            raise ValueError("Enter at least one Home Assistant tray sensor entity ID.")
        if self.provider == "middleware" and (self.entities or self.token):
            raise ValueError("Middleware accepts a service URL only.")
        return self

    def safe_summary(self) -> dict:
        return {
            **self.model_dump(mode="json", exclude={"token"}),
            "auth_configured": bool(self.token),
        }


class ConnectionInput(PrinterConnection):
    clear_token: StrictBool = False


class PrinterSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    connections: tuple[ConnectionInput, ...] = Field(max_length=MAX_CONNECTIONS)


class PrinterSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    connections: tuple[PrinterConnection, ...] = Field(
        default=(), max_length=MAX_CONNECTIONS
    )

    @model_validator(mode="after")
    def validate_connections(self):
        ids = {connection.id for connection in self.connections}
        if None in ids or len(ids) != len(self.connections):
            raise ValueError("Every printer connection needs a unique ID.")
        middleware_urls = [
            connection.url
            for connection in self.connections
            if connection.provider == "middleware"
        ]
        if len(set(middleware_urls)) != len(middleware_urls):
            raise ValueError("Use one connection per middleware installation.")
        ha_entities = [
            (connection.url, entity)
            for connection in self.connections
            if connection.provider == "home_assistant"
            for entity in connection.entities
        ]
        if len(set(ha_entities)) != len(ha_entities):
            raise ValueError(
                "A Home Assistant tray sensor can belong to only one printer."
            )
        return self

    def draft(self, body: PrinterSettingsInput) -> "PrinterSettings":
        existing = {connection.id: connection for connection in self.connections}
        requested_ids = [entry.id for entry in body.connections if entry.id is not None]
        if len(set(requested_ids)) != len(requested_ids):
            raise PrinterSettingsError("Every printer connection needs a unique ID.")
        connections = []
        for entry in body.connections:
            previous = existing.get(entry.id)
            if entry.id and previous is None:
                raise PrinterSettingsError(
                    "A printer connection changed. Reload printer settings."
                )
            if entry.clear_token and entry.token:
                raise PrinterSettingsError(
                    "Supply a new token or clear the saved token."
                )
            same_destination = previous is not None and (
                previous.url,
                previous.provider,
            ) == (entry.url, entry.provider)
            token = entry.token
            if same_destination and not token and not entry.clear_token:
                token = previous.token
            connections.append(
                PrinterConnection(
                    id=entry.id if same_destination else uuid4().hex,
                    name=entry.name,
                    provider=entry.provider,
                    url=entry.url,
                    entities=entry.entities,
                    token=token,
                )
            )
        return PrinterSettings(connections=tuple(connections))


class PrinterSettingsStore:
    def __init__(self, db_path: Path):
        self.path = db_path.with_name(db_path.name + ".printer-settings.json")

    def load(self) -> PrinterSettings:
        try:
            with self.path.open("rb") as file:
                data = file.read(MAX_SETTINGS_BYTES + 1)
        except FileNotFoundError:
            return PrinterSettings()
        except OSError:
            raise PrinterSettingsError(
                "Could not read saved printer settings. Check the data directory."
            ) from None
        try:
            if len(data) > MAX_SETTINGS_BYTES:
                raise ValueError
            return PrinterSettings.model_validate_json(data)
        except (ValueError, ValidationError):
            raise PrinterSettingsError(
                "Saved printer settings are invalid. Enter and save them again."
            ) from None

    def save(self, settings: PrinterSettings) -> None:
        data = json.dumps(settings.model_dump(mode="json"), ensure_ascii=False)
        if len(data.encode()) > MAX_SETTINGS_BYTES:
            raise PrinterSettingsError("Printer settings are too large to save.")
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=self.path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary = Path(file.name)
                if os.name == "posix":
                    os.fchmod(file.fileno(), 0o600)
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        except OSError:
            raise PrinterSettingsError(
                "Could not save printer settings. Check the data directory."
            ) from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
