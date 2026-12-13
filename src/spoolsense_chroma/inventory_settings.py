"""Private connection settings stored beside the local catalogue database."""

import json
import os
import tempfile
from contextlib import suppress
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from .inventory import InventoryConfigurationError, normalize_inventory_url


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    url: str = Field(max_length=2048)
    token: str | None = Field(default=None, max_length=4096, repr=False)
    clear_token: StrictBool = False


class ConnectionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    url: str = Field(default="", max_length=2048)
    token: str | None = Field(default=None, max_length=4096, repr=False)

    def draft(self, body: SettingsInput):
        url = normalize_inventory_url(body.url.strip())
        if body.clear_token and body.token:
            raise InventoryConfigurationError(
                "Choose a new token or remove the saved token, not both."
            )
        token = body.token or None
        if not token and not body.clear_token and url == self.url:
            token = self.token
        return ConnectionSettings(url=url, token=token if url else None)


class InventorySettingsStore:
    def __init__(self, db_path: Path):
        self.path = db_path.with_name(db_path.name + ".inventory-settings.json")

    def load(self) -> tuple[ConnectionSettings, str]:
        try:
            with self.path.open("rb") as file:
                data = file.read(16385)
        except FileNotFoundError:
            try:
                return ConnectionSettings(
                    url=normalize_inventory_url(
                        os.environ.get("CHROMA_SPOOLMAN_URL", "")
                    ),
                    token=os.environ.get("CHROMA_SPOOLMAN_TOKEN") or None,
                ), "environment" if os.environ.get("CHROMA_SPOOLMAN_URL") else "default"
            except ValidationError:
                raise InventoryConfigurationError(
                    "Spoolman environment settings exceed the supported limits."
                ) from None
        except OSError:
            raise InventoryConfigurationError(
                "Could not read saved Spoolman settings. Check data-directory permissions."
            ) from None
        try:
            if len(data) > 16384:
                raise ValueError
            settings = ConnectionSettings.model_validate_json(data)
            return ConnectionSettings(
                url=normalize_inventory_url(settings.url),
                token=settings.token if settings.url else None,
            ), "saved"
        except (ValueError, ValidationError, InventoryConfigurationError):
            raise InventoryConfigurationError(
                "Saved Spoolman settings are invalid. Enter and save the connection again."
            ) from None

    def save(self, settings: ConnectionSettings):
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
                json.dump(settings.model_dump(), file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        except OSError:
            raise InventoryConfigurationError(
                "Could not save Spoolman settings. Check data-directory permissions; existing settings were kept."
            ) from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
