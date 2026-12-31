/**
 * UI audio system for hover and click ticks.
 *
 * TODO(OQ-9): No approved pre-baked hover, click, or L85 logo sound assets
 * exist in the repository or the bot store. This module ships the mute,
 * volume, and persistence path with no sounds. Do not synthesize tones.
 *
 * WASAPI silent keep-alive is not implemented: it would need a new Rust
 * Windows audio crate, which this ticket does not add.
 */

import {
  readAudioPreferences,
  writeAudioPreferences,
  type AudioPreferences,
} from "./audioPreferences";

export const AUDIO_ASSETS_AVAILABLE = false;

export const AUDIO_ASSET_TODO =
  "TODO(OQ-9): approved pre-baked hover, click, and L85 logo sounds are not in the repository or store.";

let current: AudioPreferences = readAudioPreferences();

export function getAudioPreferences(): AudioPreferences {
  return { ...current };
}

export function setAudioPreferences(prefs: AudioPreferences): AudioPreferences {
  current = writeAudioPreferences(prefs);
  return { ...current };
}

export function reloadAudioPreferences(): AudioPreferences {
  current = readAudioPreferences();
  return { ...current };
}

export function playHoverTick(): void {
  if (!AUDIO_ASSETS_AVAILABLE || current.muted || current.volume <= 0) {
    return;
  }
}

export function playClickTick(): void {
  if (!AUDIO_ASSETS_AVAILABLE || current.muted || current.volume <= 0) {
    return;
  }
}

export function playLogoSound(): void {
  if (!AUDIO_ASSETS_AVAILABLE || current.muted || current.volume <= 0) {
    return;
  }
}
