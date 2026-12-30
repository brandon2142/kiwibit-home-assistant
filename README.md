# Kiwibit for Home Assistant

An unofficial, experimental integration for the European Kiwibit cloud API, developed and tested with the Beako smart bird feeder. Not affiliated with or endorsed by Kiwibit.

## Features
- Battery percentage, Wi-Fi signal and device status.
- On-demand WebRTC live view through Home Assistant.
- Recent capture timeline, common British bird names, thumbnails and video playback.
- Browser-compatible MP4 playback; background preparation and a private, bounded 24-hour recording cache.

This integration uses your Kiwibit cloud account. It does not provide RTSP or a native camera entity, does not bypass subscription restrictions, and cannot guarantee support for other camera models, regions or future vendor API changes. Live and recording features require a Home Assistant administrator.

## Install using Marketplace / HACS

1. In Home Assistant's Marketplace (or HACS on older supported versions), connect your GitHub account if requested.
2. Open the custom repositories interface and add `https://github.com/brandon2142/kiwibit-home-assistant` as an **Integration**.
3. Download the integration and restart Home Assistant.
4. Under Settings > Devices & services, add Kiwibit and enter the email and password for your European Kiwibit account. An existing manually configured Kiwibit entry should be retained; do not remove and re-add it when upgrading.

### Dashboard resources — set up once

In Settings > Dashboards > Resources, register these two JavaScript module URLs:

- `/kiwibit/frontend/kiwibit-live-card.js`
- `/kiwibit/frontend/kiwibit-recordings-card.js`

If migrating from a manually installed release, **edit the existing** Kiwibit resources to these URLs rather than adding duplicates. The cards are now included within the integration directory, so future Marketplace releases update them together with the Python backend. Refresh the browser after resource changes or upgrades.

Add two cards, replacing the sample entity with your Kiwibit online binary sensor:

```yaml
type: custom:kiwibit-live-card
name: Bird Feeder · Live
entity: binary_sensor.example_kiwibit_online
```

```yaml
type: custom:kiwibit-recordings-card
entity: binary_sensor.example_kiwibit_online
```

## Updates

Install new releases from Marketplace and restart Home Assistant when requested. Refresh your dashboard. There is no separate JavaScript file upload.

## Playback and privacy

Media is relayed via authenticated Home Assistant endpoints. FFmpeg already available on the HA Core host is used for browser-compatible playback; FFprobe is optional for fast remuxing. Clips up to 75 seconds and 45 MPEG-TS segments are supported by the compatibility path. Prepared videos are cached under `/config/kiwibit_recording_cache`, not in the public web directory. The cache is limited to 256 MiB, with 24-hour retention while the integration is running. HA backups may include this cache. Do not publish real account details, media, signed URLs or debug captures.

## Development

Run `python -m unittest discover -s tests -q` with aiohttp, voluptuous and FFmpeg installed. Tests use synthetic media and mocked HA APIs; they are not a full end-to-end test with a real feeder.

Community protocol references: eddieb999-sudo/vicocam and zrides/openperch. This integration is experimental.
