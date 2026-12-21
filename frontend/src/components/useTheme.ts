import { useLayoutEffect, useState } from 'react';

export type ThemePreference = 'system' | 'light' | 'dark';

const themeKey = 'hire-steward.theme';

function initialTheme(): ThemePreference {
  try {
    const stored = localStorage.getItem(themeKey);
    if (stored === 'light' || stored === 'dark') return stored;
  } catch {
    // Browser storage can be unavailable in restricted workspaces.
  }
  return 'system';
}

export function useTheme() {
  const [preference, setPreference] = useState<ThemePreference>(initialTheme);

  useLayoutEffect(() => {
    const system = window.matchMedia?.('(prefers-color-scheme: dark)');
    const apply = () => {
      document.documentElement.dataset.theme = preference === 'system'
        ? system?.matches ? 'dark' : 'light'
        : preference;
    };
    apply();
    try {
      localStorage.setItem(themeKey, preference);
    } catch {
      // The selected theme still applies for this session.
    }
    if (preference === 'system') system?.addEventListener('change', apply);
    return () => system?.removeEventListener('change', apply);
  }, [preference]);

  return [preference, setPreference] as const;
}
