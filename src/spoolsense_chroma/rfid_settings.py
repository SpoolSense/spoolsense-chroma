"""Private settings for the directly connected RFID reader."""

import os
import tempfile
from contextlib import suppress
from ipaddress import ip_address
from pathlib import Path

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

MAX_SETTINGS_BYTES = 16384
SPOOLMAN_NAMESPACE = r"^spoolman:[0-9a-f]{16}$"


class RfidSettingsError(ValueError):
    pass


def _host(value: str, *, allow_port: bool) -> str:
    value = value.strip()
    if not value:
        return ""
    if any(c.isspace() or ord(c) < 32 or c in "/?#@\\%" for c in value):
        raise ValueError("Enter a host name or IP address.")
    if not allow_port:
        with suppress(ValueError):
            return str(ip_address(value.removeprefix("[").removesuffix("]")))
        if ":" in value:
            raise ValueError("Enter the broker port separately from the host.")
    try:
        url = httpx.URL("http://" + value)
        if not url.host or (url.port is not None and not 1 <= url.port <= 65535):
            raise ValueError
    except (ValueError, httpx.InvalidURL):
        raise ValueError("Enter a host name or IP address.") from None
    return str(url).removeprefix("http://") if allow_port else url.host


class RfidConnection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    device_id: str = Field(default="", pattern=r"^(?:[a-fA-F0-9]{6})?$")
    scanner_host: str = Field(default="", max_length=255)
    broker_host: str = Field(default="", max_length=255)
    broker_port: int = Field(default=1883, ge=1, le=65535, strict=True)
    broker_username: str = Field(default="", max_length=256, repr=False)
    broker_password: str | None = Field(default=None, max_length=4096, repr=False)

    @field_validator("device_id")
    @classmethod
    def normalize_device_id(cls, value: str) -> str:
        return value.lower()

    @field_validator("scanner_host")
    @classmethod
    def validate_scanner_host(cls, value: str) -> str:
        return _host(value, allow_port=True)

    @field_validator("broker_host")
    @classmethod
    def validate_broker_host(cls, value: str) -> str:
        return _host(value, allow_port=False)

    @field_validator("broker_username", "broker_password")
    @classmethod
    def validate_broker_credentials(cls, value: str | None) -> str | None:
        if value and any(ord(c) < 32 for c in value):
            raise ValueError("Invalid broker credentials.")
        return value

    @model_validator(mode="after")
    def validate_connection(self):
        if bool(self.device_id) != bool(self.scanner_host or self.broker_host):
            raise ValueError("Enter a scanner device ID and scanner or broker host.")
        if self.broker_username and not self.broker_host:
            raise ValueError("Enter a broker host for the broker username.")
        if self.broker_password and not self.broker_username:
            raise ValueError("Enter a broker username for the broker password.")
        return self

    @property
    def transport(self) -> str | None:
        if self.broker_host:
            return "mqtt"
        if self.scanner_host:
            return "http"
        return None

    @property
    def broker_account(self) -> tuple[str, int, str]:
        return self.broker_host, self.broker_port, self.broker_username


class RfidSettings(RfidConnection):
    spoolman_namespace: str | None = Field(default=None, pattern=SPOOLMAN_NAMESPACE)

    def draft(self, body: "RfidSettingsInput", *, namespace=None) -> "RfidSettings":
        if body.clear_password and body.broker_password:
            raise RfidSettingsError("Supply a new broker password or clear it.")
        if body.trust_spoolman_ids and (not namespace or not body.device_id):
            raise RfidSettingsError(
                "Configure the RFID reader and Spoolman before confirming they use the same instance."
            )
        values = body.model_dump(
            exclude={"clear_password", "trust_spoolman_ids", "spoolman_namespace"}
        )
        if (
            not body.broker_password
            and not body.clear_password
            and body.broker_account == self.broker_account
        ):
            values["broker_password"] = self.broker_password
        if body.trust_spoolman_ids:
            values["spoolman_namespace"] = namespace
        return RfidSettings.model_validate(values)

    def safe_summary(self, namespace) -> dict:
        return {
            **self.model_dump(exclude={"broker_password", "spoolman_namespace"}),
            "transport": self.transport,
            "password_configured": bool(self.broker_password),
            "trust_spoolman_ids": bool(
                namespace and namespace == self.spoolman_namespace
            ),
            "spoolman_namespace": namespace,
        }


class RfidSettingsInput(RfidConnection):
    clear_password: StrictBool = False
    trust_spoolman_ids: StrictBool = False
    spoolman_namespace: str | None = Field(default=None, pattern=SPOOLMAN_NAMESPACE)


class RfidSettingsStore:
    def __init__(self, db_path: Path):
        self.path = db_path.with_name(db_path.name + ".rfid-settings.json")

    def load(self) -> RfidSettings:
        try:
            with self.path.open("rb") as file:
                data = file.read(MAX_SETTINGS_BYTES + 1)
        except FileNotFoundError:
            return RfidSettings()
        except OSError:
            raise RfidSettingsError("Could not read saved RFID settings.") from None
        try:
            if len(data) > MAX_SETTINGS_BYTES:
                raise ValueError
            return RfidSettings.model_validate_json(data)
        except ValueError:
            raise RfidSettingsError(
                "Saved RFID settings are invalid. Enter and save them again."
            ) from None

    def save(self, settings: RfidSettings) -> None:
        data = settings.model_dump_json().encode()
        if len(data) > MAX_SETTINGS_BYTES:
            raise RfidSettingsError("The RFID settings exceed the storage limit.")
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent,
                prefix=self.path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary = Path(file.name)
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        except OSError:
            raise RfidSettingsError(
                "Could not save RFID settings. Existing settings were kept."
            ) from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
