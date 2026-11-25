"""Config flow for the Hisense U8 TV integration."""
from __future__ import annotations

import logging
import os
from typing import Any

import voluptuous as vol
from adb_shell.adb_device_async import AdbDeviceTcpAsync

from homeassistant.config_entries import ConfigFlow, FlowResult

from .const import (
    ADB_AUTH_TIMEOUT_KEY,
    ADB_AUTH_TIMEOUT_NOKEY,
    ADB_CONNECT_TIMEOUT,
    ADB_KEY_FILENAME,
    ADB_SERVICE_NAME,
    CONF_ADB_PORT,
    CONF_HOST,
    DEFAULT_ADB_PORT,
    DOMAIN,
    TRANSACTION_GET,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_ADB_PORT, default=DEFAULT_ADB_PORT): int,
    }
)


async def _async_validate_tv(hass, host: str, port: int) -> str | None:
    """Try to connect via ADB and call getItem(pic_mode).

    Returns an error key string on failure, or None on success.
    """
    from adb_shell.auth.keygen import keygen
    from adb_shell.auth.sign_pythonrsa import PythonRSASigner

    _LOGGER.debug("Validating TV at %s:%d", host, port)
    device = AdbDeviceTcpAsync(host, port)
    try:
        # Try no-auth first (common in developer mode).
        try:
            _LOGGER.debug("Attempting no-auth connect")
            await device.connect(rsa_keys=None, auth_timeout_s=ADB_AUTH_TIMEOUT_NOKEY)
            _LOGGER.debug("No-auth connect succeeded")
        except Exception as no_auth_err:  # noqa: BLE001
            _LOGGER.debug("No-auth connect failed (%s); trying RSA key auth", no_auth_err)
            key_path = hass.config.path(ADB_KEY_FILENAME)

            def _load_keys() -> tuple[str, str]:
                if not os.path.isfile(key_path):
                    keygen(key_path)
                with open(key_path) as priv_f:
                    priv = priv_f.read()
                with open(key_path + ".pub") as pub_f:
                    pub = pub_f.read()
                return priv, pub

            priv, pub = await hass.async_add_executor_job(_load_keys)
            signer = PythonRSASigner(pub, priv)
            _LOGGER.debug("Attempting RSA key connect")
            await device.connect(rsa_keys=[signer], auth_timeout_s=ADB_AUTH_TIMEOUT_KEY)
            _LOGGER.debug("RSA key connect succeeded")

        _LOGGER.debug("Running pic_mode shell command")
        raw = await device.shell(
            f"service call '{ADB_SERVICE_NAME}' {TRANSACTION_GET} "
            f"s16 '{{\"get_value\":\"pic_mode\"}}'"
        )
        _LOGGER.debug("Shell response: %s", raw)
        if "Parcel(" not in raw:
            _LOGGER.error("Unexpected response from TV: %s", raw)
            return "cannot_connect"
        return None

    except Exception as err:  # noqa: BLE001
        _LOGGER.error("Validation failed for %s:%d: %s", host, port, err, exc_info=True)
        return "cannot_connect"
    finally:
        try:
            await device.close()
        except Exception:  # noqa: BLE001
            pass


class HisenseU8FlowHandler(ConfigFlow, domain=DOMAIN):
    """Handle the Hisense U8 config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            host: str = user_input[CONF_HOST].strip()
            port: int = user_input.get(CONF_ADB_PORT, DEFAULT_ADB_PORT)

            error_key = await _async_validate_tv(self.hass, host, port)
            if error_key:
                errors["base"] = error_key
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Hisense U8 ({host})",
                    data={CONF_HOST: host, CONF_ADB_PORT: port},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_SCHEMA,
            errors=errors,
        )
