export const AUDIO_STORAGE_KEY = "rsv2.uiAudio";

export interface AudioPreferences {
  muted: boolean;
  volume: number;
}

/**
 * Identity defaults: not muted, no attenuation.
 * Spec Section 3 requires persisted mute and a volume control; it does not
 * name a numeric default. Volume 1 is the identity (no invented attenuation).
 */
export const DEFAULT_AUDIO_PREFERENCES: AudioPreferences = {
  muted: false,
  volume: 1,
};

function clampVolume(value: number): number {
  if (!Number.isFinite(value)) {
    return DEFAULT_AUDIO_PREFERENCES.volume;
  }
  if (value < 0) {
    return 0;
  }
  if (value > 1) {
    return 1;
  }
  return value;
}

export function readAudioPreferences(
  storage: Pick<Storage, "getItem"> | null = typeof localStorage === "undefined"
    ? null
    : localStorage
): AudioPreferences {
  if (!storage) {
    return { ...DEFAULT_AUDIO_PREFERENCES };
  }
  try {
    const raw = storage.getItem(AUDIO_STORAGE_KEY);
    if (!raw) {
      return { ...DEFAULT_AUDIO_PREFERENCES };
    }
    const parsed = JSON.parse(raw) as Partial<AudioPreferences>;
    return {
      muted: Boolean(parsed.muted),
      volume: clampVolume(
        typeof parsed.volume === "number"
          ? parsed.volume
          : DEFAULT_AUDIO_PREFERENCES.volume
      ),
    };
  } catch {
    return { ...DEFAULT_AUDIO_PREFERENCES };
  }
}

export function writeAudioPreferences(
  prefs: AudioPreferences,
  storage: Pick<Storage, "setItem"> | null = typeof localStorage === "undefined"
    ? null
    : localStorage
): AudioPreferences {
  const next: AudioPreferences = {
    muted: Boolean(prefs.muted),
    volume: clampVolume(prefs.volume),
  };
  if (storage) {
    storage.setItem(AUDIO_STORAGE_KEY, JSON.stringify(next));
  }
  return next;
}
