# Hisense U8 TV

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)

Picture mode control, content type detection (SDR / HDR / Dolby Vision) and on-screen notifications for Hisense U8-series Google TVs in Home Assistant, over local ADB.

## Features

- **Picture mode select**: read and set the TV's picture mode (Vivid, Standard, Theater Day, Theater Night, Filmmaker, DV IQ, DV Dark, …). The list follows the content type, since Dolby Vision only offers a subset of modes.
- **Content type sensor**: reports `SDR`, `HDR` or `Dolby Vision`, read from the TV's own signal flags, including for HDMI sources such as an Apple TV. HDR10+ is reported as `HDR`.
- **Content type override select**: force SDR / HDR / Dolby Vision instead of `Auto` if you ever need to.
- **`hisense_u8.notify` action**: on-screen toast notifications through the [Notifications for Android TV](https://play.google.com/store/apps/details?id=de.cyberdream.androidtv.notifications.google) app. If the app's server has been killed by the TV's standby cleanup, it is relaunched over ADB automatically.
- **Fully local**: no cloud, polls every 30 s.

## Requirements

- A Hisense U8-series Google TV (developed against a 2024 U8 75"; other Hisense Google TVs using the same `vendor.vt.hs_av_service` service may work)
- **Developer options → USB debugging** enabled on the TV, with ADB over the network on port 5555
- Optional, for visible notifications: the **Notifications for Android TV** app on the TV and Home Assistant's [Notifications for Android TV](https://www.home-assistant.io/integrations/nfandroidtv/) integration pointed at the same TV IP

## Installation

### HACS (recommended)

1. In HACS, go to **Integrations** → **⋮** → **Custom repositories**
2. Add `https://github.com/jcconnell/ha-hisense-u8` with category **Integration**
3. Install **Hisense U8 TV** and restart Home Assistant
4. Go to **Settings → Devices & Services → Add Integration → Hisense U8 TV** and enter the TV's IP

The first connection makes the TV show an **Allow USB debugging?** prompt. Accept it and tick **Always allow from this computer**.

### Manual

Copy `custom_components/hisense_u8/` into your Home Assistant `config/custom_components/` directory, then restart.

## Entities

| Entity | Description |
|---|---|
| `select.<name>_picture_mode` | Current picture mode; selecting an option changes it on the TV |
| `select.<name>_content_type` | `Auto` (default), or force `SDR` / `HDR` / `Dolby Vision` |
| `sensor.<name>_content_type` | Detected (or forced) content type |

## Notifications

```yaml
action: hisense_u8.notify
data:
  title: Front door
  message: Someone is at the door
  duration: 8        # seconds, 1–30 (default 5)
  position: 3        # 0 bottom-right, 1 bottom-left, 2 top-right, 3 top-left, 4 center
```

With the nfandroidtv integration set up for the same IP, this shows an overlay toast. If the companion app's server is down, the integration relaunches it over ADB, reloads the nfandroidtv entry and then sends. Without nfandroidtv it falls back to `cmd notification post`, which most TV launchers don't show visibly.

Use `hisense_u8.notify` rather than calling the nfandroidtv notify action directly: only this action restarts the companion app when the TV has killed it.

## How it works

Everything runs over ADB shell against the TV's `vendor.vt.hs_av_service.IHisSystemApiAidl/default` binder service:

- **Picture mode**: `getItem {"get_value":"pic_mode"}` / `setItem {"pic_mode":N}`
- **Content type**: the same read-only `get_video_all` request the TV's Settings app uses, returning `is_dolby`, `is_hdr`, `is_hdr10_plus` and `pic_mode` in one call. If a firmware ever stops answering it, the integration logs a warning once and falls back to detecting Dolby Vision by briefly setting a DV-incompatible picture mode and restoring it.

The TV remembers a separate picture mode per signal type (SDR, HDR, Dolby Vision), so a mode you set while watching HDR won't carry over to Dolby Vision content.

## License

MIT
