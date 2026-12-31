import React, {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
} from "react";
import {
  getAudioPreferences,
  setAudioPreferences,
} from "./uiAudio";
import type { AudioPreferences } from "./audioPreferences";

interface AudioContextValue {
  prefs: AudioPreferences;
  setMuted: (muted: boolean) => void;
  setVolume: (volume: number) => void;
}

const AudioContext = createContext<AudioContextValue | null>(null);

export const AudioProvider: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => {
  const [prefs, setPrefs] = useState<AudioPreferences>(() =>
    getAudioPreferences()
  );

  const setMuted = useCallback((muted: boolean) => {
    setPrefs(setAudioPreferences({ ...getAudioPreferences(), muted }));
  }, []);

  const setVolume = useCallback((volume: number) => {
    setPrefs(setAudioPreferences({ ...getAudioPreferences(), volume }));
  }, []);

  const value = useMemo(
    () => ({ prefs, setMuted, setVolume }),
    [prefs, setMuted, setVolume]
  );

  return <AudioContext.Provider value={value}>{children}</AudioContext.Provider>;
};

export function useAudioPreferences(): AudioContextValue {
  const ctx = useContext(AudioContext);
  if (!ctx) {
    throw new Error("useAudioPreferences requires AudioProvider");
  }
  return ctx;
}
