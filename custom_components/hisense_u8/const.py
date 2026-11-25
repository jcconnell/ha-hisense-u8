"""Constants for the Hisense U8 TV integration."""

DOMAIN = "hisense_u8"

CONF_HOST = "host"
CONF_ADB_PORT = "adb_port"
DEFAULT_ADB_PORT = 5555

ADB_KEY_FILENAME = "hisense_u8_adb_key"

# Binder service accessible from ADB shell (uid=2000)
ADB_SERVICE_NAME = "vendor.vt.hs_av_service.IHisSystemApiAidl/default"
TRANSACTION_GET = 1  # getItem(String json) -> String
TRANSACTION_SET = 2  # setItem(String json) -> int

SCAN_INTERVAL_SECONDS = 30
ADB_CONNECT_TIMEOUT = 9.0
ADB_AUTH_TIMEOUT_NOKEY = 1.0
ADB_AUTH_TIMEOUT_KEY = 10.0

# ---------------------------------------------------------------------------
# Picture mode maps
# ---------------------------------------------------------------------------

# SDR mode names confirmed via live TV testing against Settings UI.
# IMAX (8) and Auto (200) omitted — IMAX causes artifacts on non-IMAX content,
# Auto is rejected (-1) for SDR content.
PICTURE_MODES_SDR: dict[str, int] = {
    "Vivid": 0,
    "Standard": 1,
    "Energy Saving": 2,
    "Theater Day": 3,
    "PC/Game": 4,
    "Sports": 5,
    "Theater Night": 6,
    "Filmmaker": 7,
}

# HDR mode names confirmed via live TV testing against Settings UI.
# Mode 6 (Theater Night) has no "HDR" prefix — confirmed by picture change,
# Settings UI does not reflect externally-set modes reliably.
PICTURE_MODES_HDR: dict[str, int] = {
    "HDR Vivid": 0,
    "HDR Standard": 1,
    "HDR Energy Saving": 2,
    "HDR Theater": 3,
    "HDR Game": 4,
    "HDR Sports": 5,
    "Theater Night": 6,
    "FILMMAKER MODE": 7,
    "IMAX Mode": 8,
}

# Dolby Vision uses the same integers but only a subset, with different labels.
# Confirmed from ModeEntryProvider.java resource IDs:
#   get(0) → title_picture_mode_dolby_vision_bright (or _iq if DV IQ enabled)
#   get(1) → title_picture_mode_dolby_vision_dark
#   get(2) → title_picture_mode_dolby_vision_custom
#   get(4) → title_picture_mode_dolby_vision_game
#   get(6) → Theater Night
# The Hisense U8 supports Dolby Vision IQ so mode 0 is labelled "DV IQ".
PICTURE_MODES_DV: dict[str, int] = {
    "DV IQ": 0,
    "DV Dark": 1,
    "DV Custom": 2,
    "DV Game": 4,
    "Theater Night": 6,
}

# Reverse lookup int -> name
PICTURE_MODE_REVERSE_SDR: dict[int, str] = {v: k for k, v in PICTURE_MODES_SDR.items()}
PICTURE_MODE_REVERSE_HDR: dict[int, str] = {v: k for k, v in PICTURE_MODES_HDR.items()}
PICTURE_MODE_REVERSE_DV: dict[int, str] = {v: k for k, v in PICTURE_MODES_DV.items()}

# ---------------------------------------------------------------------------
# Content type
# ---------------------------------------------------------------------------

CONTENT_TYPE_AUTO = "Auto"
CONTENT_TYPE_SDR = "SDR"
CONTENT_TYPE_HDR = "HDR"
CONTENT_TYPE_DV = "Dolby Vision"

CONTENT_TYPE_OPTIONS = [
    CONTENT_TYPE_AUTO,
    CONTENT_TYPE_SDR,
    CONTENT_TYPE_HDR,
    CONTENT_TYPE_DV,
]

# ---------------------------------------------------------------------------
# "Notifications for Android TV" companion app (used by HA's nfandroidtv)
# ---------------------------------------------------------------------------

NFANDROIDTV_DOMAIN = "nfandroidtv"
NFANDROIDTV_PORT = 7676
# The app's HTTP server lives in a foreground service that is only auto-started
# on BOOT_COMPLETED.  Hisense "fast standby" kills it and never re-boots, so we
# relaunch it the same way the app's own boot receiver does: open the leanback
# activity with Close=yes, which starts the service and finishes immediately.
NFANDROIDTV_START_CMD = (
    "am start -n de.cyberdream.androidtv.notifications.google/"
    "de.cyberdream.smarttv.leanback.MainActivityLeanBack --es Close yes"
)
NFANDROIDTV_START_WAIT_S = 10.0

# ---------------------------------------------------------------------------
# HA service names
# ---------------------------------------------------------------------------

SERVICE_NOTIFY = "notify"
