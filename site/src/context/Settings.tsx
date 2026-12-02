// The viewer's preferences (this browser only): read items too, printer sound.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { sound } from "../lib/sound";
import { PREFS_KEY, load, save } from "../lib/storage";

interface Prefs { items: boolean; sound: boolean }
interface SettingsValue extends Prefs {
  setItems: (on: boolean) => void;
  toggleSound: () => void;
}

const SettingsContext = createContext<SettingsValue | null>(null);

function initialPrefs(): Prefs {
  const stored = load<Partial<Prefs>>(PREFS_KEY, {});
  return {
    items: typeof stored.items === "boolean" ? stored.items : true,
    sound: stored.sound !== false,
  };
}

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<Prefs>(initialPrefs);

  useEffect(() => {
    sound.setEnabled(prefs.sound);
    save(PREFS_KEY, prefs);
  }, [prefs]);

  // Browsers allow audio only after a user gesture; unlock on the first one.
  useEffect(() => {
    const unlock = () => sound.unlock();
    const types = ["pointerdown", "keydown", "drop", "paste"] as const;
    types.forEach((type) => window.addEventListener(type, unlock, { once: true, capture: true }));
    return () => types.forEach((type) => window.removeEventListener(type, unlock, { capture: true }));
  }, []);

  const setItems = useCallback((items: boolean) => setPrefs((p) => ({ ...p, items })), []);
  const toggleSound = useCallback(() => {
    setPrefs((p) => {
      const on = !p.sound;
      if (on) { sound.setEnabled(true); sound.unlock(); sound.stamp(); } // a small sample
      return { ...p, sound: on };
    });
  }, []);

  const value = useMemo(() => ({ ...prefs, setItems, toggleSound }), [prefs, setItems, toggleSound]);
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): SettingsValue {
  const value = useContext(SettingsContext);
  if (!value) throw new Error("useSettings outside SettingsProvider");
  return value;
}
