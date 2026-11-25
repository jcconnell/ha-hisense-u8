"""DataUpdateCoordinator for the Hisense U8 TV integration."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import timedelta, datetime
from typing import Any

from adb_shell.adb_device_async import AdbDeviceTcpAsync
from adb_shell.auth.keygen import keygen
from adb_shell.auth.sign_pythonrsa import PythonRSASigner

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    ADB_AUTH_TIMEOUT_KEY,
    ADB_AUTH_TIMEOUT_NOKEY,
    ADB_KEY_FILENAME,
    ADB_SERVICE_NAME,
    CONF_ADB_PORT,
    CONF_HOST,
    CONTENT_TYPE_AUTO,
    CONTENT_TYPE_DV,
    CONTENT_TYPE_HDR,
    CONTENT_TYPE_SDR,
    DEFAULT_ADB_PORT,
    DOMAIN,
    NFANDROIDTV_DOMAIN,
    NFANDROIDTV_PORT,
    NFANDROIDTV_START_CMD,
    NFANDROIDTV_START_WAIT_S,
    PICTURE_MODE_REVERSE_SDR,
    PICTURE_MODE_REVERSE_DV,
    SCAN_INTERVAL_SECONDS,
    TRANSACTION_GET,
    TRANSACTION_SET,
)

# Mode integer used to probe for Dolby Vision: Theater Day (3) is valid in
# SDR/HDR but rejected by the TV with return code -1 when DV is active.
_DV_PROBE_MODE = 3

# Modes that can ONLY be set while DV is NOT active.  If the current mode is
# one of these we know definitively that DV is not active — no probe needed.
_SDR_ONLY_MODES: frozenset[int] = frozenset({3, 5, 7, 8, 200})

# hisense_u8.notify takes position 0-4; nfandroidtv wants these names.
_NFANDROIDTV_POSITIONS: dict[int, str] = {
    0: "bottom-right",
    1: "bottom-left",
    2: "top-right",
    3: "top-left",
    4: "center",
}

# Keys requested from the TV's read-only get_video_all query.
_VIDEO_STATE_KEYS = ("pic_mode", "is_dolby", "is_hdr", "is_hdr10_plus")

# How long to cache a probe result before re-probing (seconds).
_DV_PROBE_TTL = 300  # 5 minutes

_LOGGER = logging.getLogger(__name__)


def _parse_parcel_string(raw: str) -> str:
    """Extract a UTF-16LE string from a ``service call`` parcel hex dump.

    The dump looks like::

        Result: Parcel(
          0x00000000: 00000000 0e000000 7b002200 ...  '........{.".p.i.'
          ...
        )

    Strategy: collect every single-quoted fragment from data lines,
    concatenate them, remove dot placeholders for null/padding bytes,
    then extract the first JSON object found.
    """
    fragments = re.findall(r"'([^']*)'", raw)
    if not fragments:
        raise ValueError(f"No quoted content in parcel output: {raw!r}")

    joined = "".join(fragments)
    # Dots represent 0x00 bytes displayed as '.' in the ASCII annotation column.
    cleaned = joined.replace(".", "")

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object in parcel content: {cleaned!r}")

    return cleaned[start : end + 1]


class HisenseU8Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Manages the ADB connection and polls TV state every 30 seconds."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
        )
        self._host: str = entry.data[CONF_HOST]
        self._port: int = entry.data.get(CONF_ADB_PORT, DEFAULT_ADB_PORT)
        self._adb: AdbDeviceTcpAsync | None = None
        self._key_path: str = hass.config.path(ADB_KEY_FILENAME)
        # Content type override is set by the content-type select entity.
        # It is stored here so the picture-mode select can read it without
        # a separate coordinator or service call.
        self.content_type_override: str = CONTENT_TYPE_AUTO
        # Auto-detected content type (SDR / HDR / Dolby Vision).
        # Only meaningful when content_type_override == CONTENT_TYPE_AUTO.
        self._detected_content_type: str = CONTENT_TYPE_SDR
        # Last pic_mode seen; used to detect mode changes that trigger a re-probe.
        self._last_pic_mode_int: int | None = None
        # Timestamp of the last successful DV probe.
        self._last_probe_time: datetime | None = None
        # Whether we've already warned that get_video_all is unsupported.
        self._video_state_warned: bool = False

    # ------------------------------------------------------------------
    # ADB key management
    # ------------------------------------------------------------------

    def _load_or_create_signer(self) -> PythonRSASigner:
        """Return a PythonRSASigner, generating key files on first call."""
        if not os.path.isfile(self._key_path):
            _LOGGER.debug("Generating ADB RSA key pair at %s", self._key_path)
            keygen(self._key_path)
        with open(self._key_path) as priv_f:
            priv = priv_f.read()
        with open(self._key_path + ".pub") as pub_f:
            pub = pub_f.read()
        return PythonRSASigner(pub, priv)

    # ------------------------------------------------------------------
    # ADB connection lifecycle
    # ------------------------------------------------------------------

    async def _async_connect(self) -> None:
        """Open a fresh ADB connection to the TV."""
        if self._adb is not None:
            try:
                await self._adb.close()
            except Exception:  # noqa: BLE001
                pass
            self._adb = None

        device = AdbDeviceTcpAsync(self._host, self._port)

        # Try connecting without RSA auth first (works if TV already trusts
        # the host or has auth disabled, which is common in developer mode).
        try:
            await device.connect(rsa_keys=None, auth_timeout_s=ADB_AUTH_TIMEOUT_NOKEY)
            self._adb = device
            _LOGGER.debug("ADB connected to %s:%d (no auth)", self._host, self._port)
            return
        except Exception:  # noqa: BLE001
            _LOGGER.debug("No-auth connect failed; retrying with RSA keys")

        signer = await self.hass.async_add_executor_job(self._load_or_create_signer)
        try:
            await device.connect(rsa_keys=[signer],
                                  auth_timeout_s=ADB_AUTH_TIMEOUT_KEY)
        except Exception as exc:
            raise ConnectionError(
                f"ADB connect to {self._host}:{self._port} failed: {exc}"
            ) from exc

        self._adb = device
        _LOGGER.debug("ADB connected to %s:%d (RSA auth)", self._host, self._port)

    async def _async_ensure_connected(self) -> None:
        """Connect if not already connected or if connection was lost."""
        if self._adb is None or not self._adb.available:
            await self._async_connect()

    # ------------------------------------------------------------------
    # Low-level shell helpers
    # ------------------------------------------------------------------

    async def async_shell(self, cmd: str) -> str:
        """Run a shell command and return stdout."""
        await self._async_ensure_connected()
        return await self._adb.shell(cmd)

    async def _service_call(self, transaction: int, json_arg: str) -> str:
        """Invoke a binder transaction on IHisSystemApiAidl and return stdout."""
        cmd = (
            f"service call '{ADB_SERVICE_NAME}' {transaction} "
            f"s16 '{json_arg}'"
        )
        return await self.async_shell(cmd)

    # ------------------------------------------------------------------
    # Picture mode API
    # ------------------------------------------------------------------

    async def async_get_pic_mode(self) -> int:
        """Query the current picture mode integer from the TV."""
        raw = await self._service_call(TRANSACTION_GET, '{"get_value":"pic_mode"}')
        json_str = _parse_parcel_string(raw)
        data = json.loads(json_str)
        return int(data["pic_mode"])

    async def async_set_pic_mode(self, mode_int: int) -> None:
        """Send a picture mode change to the TV."""
        payload = json.dumps({"pic_mode": mode_int}, separators=(",", ":"))
        await self._service_call(TRANSACTION_SET, payload)

    # ------------------------------------------------------------------
    # HDR / Dolby Vision detection
    # ------------------------------------------------------------------

    async def async_get_video_state(self) -> dict[str, int]:
        """Read picture mode and signal flags in one read-only getItem call.

        Uses the same ``get_video_all`` request the TV's own Settings app
        (PictureMainFragment.REQUEST_MAP) sends.  Returns e.g.
        ``{"pic_mode": 1, "is_dolby": 1, "is_hdr": 0, "is_hdr10_plus": 0}``.
        Raises ValueError/KeyError if the firmware does not answer it.
        """
        request = json.dumps(
            {"cmd": "get_video_all", "msg": {k: ["value"] for k in _VIDEO_STATE_KEYS}},
            separators=(",", ":"),
        )
        raw = await self._service_call(TRANSACTION_GET, request)
        data = json.loads(_parse_parcel_string(raw))
        if data.get("ack") != "get_video_all":
            raise ValueError(f"Unexpected get_video_all reply: {data!r}")
        msg = data["msg"]
        state = {
            key: int(msg[key]["value"])
            for key in _VIDEO_STATE_KEYS
            if isinstance(msg.get(key), dict) and "value" in msg[key]
        }
        if "pic_mode" not in state or "is_dolby" not in state:
            raise KeyError(f"get_video_all reply missing keys: {msg!r}")
        return state

    @staticmethod
    def _content_type_from_flags(state: dict[str, int]) -> str:
        """Map the TV's signal flags to a content type label."""
        if state.get("is_dolby"):
            return CONTENT_TYPE_DV
        if state.get("is_hdr") or state.get("is_hdr10_plus"):
            return CONTENT_TYPE_HDR
        return CONTENT_TYPE_SDR

    async def async_get_hdr_active(self) -> bool:
        """Return True if any HDR layer is currently active on the display."""
        result = await self.async_shell(
            "dumpsys display 2>/dev/null | grep mIsHdrLayerPresent"
        )
        return "true" in result.lower()

    async def async_probe_dolby_vision(self, current_pic_mode: int) -> bool:
        """Detect Dolby Vision by probing with a DV-incompatible mode.

        The TV returns -1 (0xFFFFFFFF) when asked to set a mode that is not
        valid for the current content type.  Theater Day (3) is only valid
        for SDR/HDR, so attempting to set it while DV is active yields -1
        with no visible side effect — the mode remains unchanged.

        When DV is NOT active the probe succeeds (returns +1) and mode 3 is
        applied, so we immediately restore the original mode.
        """
        raw = await self._service_call(
            TRANSACTION_SET,
            f'{{"pic_mode":{_DV_PROBE_MODE}}}',
        )
        # The parcel for an int return is: 4-byte status + 4-byte value.
        # service call renders it as e.g. "Result: Parcel(00000000 ffffffff ...)"
        is_dv = "ffffffff" in raw.lower()

        if not is_dv:
            # Probe succeeded: mode was changed — restore the original.
            await self.async_set_pic_mode(current_pic_mode)

        return is_dv

    # ------------------------------------------------------------------
    # Notification
    # ------------------------------------------------------------------

    async def _async_port_open(self, port: int, timeout: float = 1.5) -> bool:
        """Return True if a TCP connection to the TV on ``port`` succeeds."""
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(self._host, port), timeout
            )
        except (OSError, asyncio.TimeoutError):
            return False
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return True

    async def async_ensure_notification_server(self) -> bool:
        """Make sure the Notifications for Android TV server is listening.

        If port 7676 is closed (the app's foreground service was killed,
        typically by the TV's standby cleanup), relaunch it over ADB and wait
        for the port to come up.  Returns True if the server is reachable.
        """
        if await self._async_port_open(NFANDROIDTV_PORT):
            return True

        _LOGGER.info(
            "Notifications for Android TV server on %s:%d is down; restarting it via ADB",
            self._host, NFANDROIDTV_PORT,
        )
        try:
            await self.async_shell(NFANDROIDTV_START_CMD)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Could not relaunch notifications app via ADB: %s", exc)
            return False

        loop = asyncio.get_running_loop()
        deadline = loop.time() + NFANDROIDTV_START_WAIT_S
        while loop.time() < deadline:
            await asyncio.sleep(0.5)
            if await self._async_port_open(NFANDROIDTV_PORT):
                _LOGGER.info("Notifications for Android TV server is back up")
                return True

        _LOGGER.warning(
            "Notifications for Android TV server did not come up within %.0fs",
            NFANDROIDTV_START_WAIT_S,
        )
        return False

    async def _async_prepare_nfandroidtv(self) -> ConfigEntry | None:
        """Return a loaded nfandroidtv entry for this TV, reviving it if needed."""
        entries = self.hass.config_entries.async_entries(NFANDROIDTV_DOMAIN)
        entry = next(
            (e for e in entries if e.data.get("host") == self._host), None
        )
        if entry is None or entry.disabled_by is not None:
            return None

        if not await self.async_ensure_notification_server():
            return None

        if entry.state is not ConfigEntryState.LOADED:
            # The entry is sitting in setup_retry because the server was down
            # when HA last tried.  Reload now rather than waiting for backoff.
            _LOGGER.debug("Reloading nfandroidtv entry %s", entry.title)
            await self.hass.config_entries.async_reload(entry.entry_id)

        return entry if entry.state is ConfigEntryState.LOADED else None

    async def async_notify(
        self,
        title: str,
        message: str,
        duration: int = 5,
        position: int = 0,
    ) -> None:
        """Display a notification on the TV screen.

        Tries the ``nfandroidtv`` integration first (Notifications for Android
        TV companion app), which renders as a visible overlay toast.  If the
        app's server has been killed it is relaunched over ADB first.  Falls
        back to ``cmd notification post`` via ADB when nfandroidtv is not
        configured or cannot be reached.
        """
        from homeassistant.util import slugify  # local import – avoid circular

        matching_entry = await self._async_prepare_nfandroidtv()
        if matching_entry is not None:
            service_name = slugify(matching_entry.title)
            try:
                await self.hass.services.async_call(
                    "notify",
                    service_name,
                    {
                        "title": title,
                        "message": message,
                        # nfandroidtv expects position *names*, not ints.
                        "data": {
                            "duration": duration,
                            "position": _NFANDROIDTV_POSITIONS.get(
                                position, "bottom-right"
                            ),
                        },
                    },
                    blocking=True,
                )
                _LOGGER.debug(
                    "TV notify sent via nfandroidtv [%s]: [%s] %s",
                    service_name, title, message,
                )
                return
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning(
                    "nfandroidtv notify failed (%s), falling back to ADB: %s",
                    service_name, exc,
                )

        # ADB fallback – does not render as a visible overlay on most TV OSes.
        safe_title = title.replace("'", "")[:80]
        safe_msg = message.replace("'", "")[:200]
        try:
            await self.async_shell(
                f"cmd notification post -S bigtext "
                f"-t '{safe_title}' 'ha_notify' '{safe_msg}'"
            )
            _LOGGER.debug("TV notify sent via ADB: [%s] %s", safe_title, safe_msg)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("TV notify failed: %s", exc)

    # ------------------------------------------------------------------
    # Content type state machine
    # ------------------------------------------------------------------

    async def _async_update_content_type(self, pic_mode_int: int) -> None:
        """Update _detected_content_type using cached probe results.

        Probe trigger rules (in priority order):
        1. Current mode is SDR-only (3/5/7/8/200) → definitively not DV,
           no probe needed.
        2. Mode changed since last poll → re-probe immediately (content may
           have switched).
        3. Cache expired (>5 min since last probe) → re-probe.
        4. Otherwise → use cached result.

        When DV is active the probe returns -1 with no side effects.
        When DV is not active the probe temporarily sets mode 3, then
        immediately restores the original.
        """
        mode_changed = pic_mode_int != self._last_pic_mode_int
        self._last_pic_mode_int = pic_mode_int

        # Fast path: SDR-only modes can't be set while DV is active.
        if pic_mode_int in _SDR_ONLY_MODES:
            self._detected_content_type = CONTENT_TYPE_SDR
            self._last_probe_time = datetime.now()
            return

        # Decide whether to run the probe.
        cache_expired = (
            self._last_probe_time is None
            or (datetime.now() - self._last_probe_time).total_seconds() > _DV_PROBE_TTL
        )
        if not mode_changed and not cache_expired:
            return  # Use cached result.

        _LOGGER.debug(
            "Running DV probe (mode_changed=%s, cache_expired=%s)",
            mode_changed, cache_expired,
        )
        is_dv = await self.async_probe_dolby_vision(pic_mode_int)
        self._detected_content_type = CONTENT_TYPE_DV if is_dv else CONTENT_TYPE_HDR
        self._last_probe_time = datetime.now()
        _LOGGER.debug("DV probe result: %s", self._detected_content_type)

    # ------------------------------------------------------------------
    # DataUpdateCoordinator
    # ------------------------------------------------------------------

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch current TV state; called automatically on the polling interval."""
        try:
            await self._async_ensure_connected()

            # Preferred path: ask the TV directly (read-only, no side effects).
            video_state: dict[str, int] | None = None
            try:
                video_state = await self.async_get_video_state()
            except (ValueError, KeyError) as exc:
                if not self._video_state_warned:
                    _LOGGER.warning(
                        "get_video_all query unsupported (%s); falling back to "
                        "picture-mode probing for Dolby Vision detection", exc,
                    )
                    self._video_state_warned = True

            if video_state is not None:
                pic_mode_int = video_state["pic_mode"]
            else:
                pic_mode_int = await self.async_get_pic_mode()
            hdr_active = await self.async_get_hdr_active()

            # Content type detection (only when override is Auto).
            if self.content_type_override == CONTENT_TYPE_AUTO:
                if video_state is not None:
                    self._detected_content_type = self._content_type_from_flags(
                        video_state
                    )
                    self._last_pic_mode_int = pic_mode_int
                else:
                    # Legacy fallback: briefly sets Theater Day to test for DV.
                    await self._async_update_content_type(pic_mode_int)

        except Exception as exc:
            self._adb = None
            raise UpdateFailed(
                f"Error communicating with TV at {self._host}: {exc}"
            ) from exc

        # Resolve effective content type.
        if self.content_type_override != CONTENT_TYPE_AUTO:
            effective_content_type = self.content_type_override
        else:
            effective_content_type = self._detected_content_type

        # Choose mode name from the correct lookup table.
        if effective_content_type == CONTENT_TYPE_DV:
            mode_name = PICTURE_MODE_REVERSE_DV.get(pic_mode_int)
        else:
            mode_name = PICTURE_MODE_REVERSE_SDR.get(pic_mode_int)

        _LOGGER.debug(
            "TV state: pic_mode=%d (%s), hdr_active=%s, content_type=%s",
            pic_mode_int, mode_name, hdr_active, effective_content_type,
        )
        return {
            "pic_mode_int": pic_mode_int,
            "pic_mode_name": mode_name,
            "hdr_active": hdr_active,
            "is_hdr10_plus": bool(video_state and video_state.get("is_hdr10_plus")),
            "detection_method": "tv_flags" if video_state is not None else "probe",
            "content_type_override": self.content_type_override,
            "detected_content_type": self._detected_content_type,
            "effective_content_type": effective_content_type,
        }

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    async def async_close(self) -> None:
        """Close the ADB connection on integration unload."""
        if self._adb is not None:
            try:
                await self._adb.close()
            except Exception:  # noqa: BLE001
                pass
            self._adb = None
