# Changelog

## 0.3.8 — Common bird names
- Translate recognised scientific species labels on the server, including previously recorded captures, so both timeline and playback show readable English names.
- Preserve unknown or missing identifications rather than guessing a species.
- Leave recording media, playback preparation and dashboard resources unchanged.

## 0.3.7 — Integration icon
- Include original bird-camera icon at normal and high DPI sizes for Home Assistant's local brand images.

## 0.3.6 — Marketplace packaging
- Bundle the live and recordings dashboard modules inside the integration.
- Serve the two JavaScript modules at stable paths without long-lived browser caching.
- Add repository metadata, setup instructions and CI checks.
- Retain the 0.3.5 recording fixes and common-name mapping.

## 0.3.5
- Support fractional one-minute recordings with bounded 75-second preparation.
- Increase the per-recording data limits.
- Include common British bird names.

## 0.3.3
- Fast video remux when possible, compatible transcoding fallback, background preparation and persistent bounded cache.

## 0.3.1–0.3.2
- Authenticated media relay, then MP4 conversion for browsers.

## 0.2–0.3
- Live view and recording timeline.
