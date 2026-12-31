/** @vitest-environment jsdom */
import { afterEach, describe, expect, it } from "vitest";
import {
  AUDIO_STORAGE_KEY,
  DEFAULT_AUDIO_PREFERENCES,
  readAudioPreferences,
  writeAudioPreferences,
} from "./audioPreferences";
import {
  AUDIO_ASSETS_AVAILABLE,
  getAudioPreferences,
  playClickTick,
  playHoverTick,
  reloadAudioPreferences,
  setAudioPreferences,
} from "./uiAudio";

afterEach(() => {
  localStorage.clear();
  reloadAudioPreferences();
});

describe("audio persistence", () => {
  it("returns identity defaults when nothing is stored", () => {
    expect(readAudioPreferences()).toEqual(DEFAULT_AUDIO_PREFERENCES);
  });

  it("persists mute and volume in localStorage", () => {
    writeAudioPreferences({ muted: true, volume: 0.4 });
    expect(JSON.parse(localStorage.getItem(AUDIO_STORAGE_KEY) ?? "{}")).toEqual({
      muted: true,
      volume: 0.4,
    });
    expect(readAudioPreferences()).toEqual({ muted: true, volume: 0.4 });
  });

  it("reloads persisted preferences through the audio module", () => {
    setAudioPreferences({ muted: true, volume: 0.25 });
    localStorage.setItem(
      AUDIO_STORAGE_KEY,
      JSON.stringify({ muted: false, volume: 0.8 })
    );
    expect(reloadAudioPreferences()).toEqual({ muted: false, volume: 0.8 });
    expect(getAudioPreferences()).toEqual({ muted: false, volume: 0.8 });
  });

  it("ships with no pre-baked sound assets and does not throw when ticks are requested", () => {
    expect(AUDIO_ASSETS_AVAILABLE).toBe(false);
    expect(() => {
      playHoverTick();
      playClickTick();
    }).not.toThrow();
  });
});
