import { Select, SelectItem, Theme } from '@carbon/react'
import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import type { ChangeEvent, ReactNode } from 'react'

export type ThemePreference = 'system' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'

export const THEME_STORAGE_KEY = 'fieldwork.theme-preference'

type FieldworkThemeContext = {
  preference: ThemePreference
  resolvedTheme: ResolvedTheme
  setPreference: (preference: ThemePreference) => void
}

const ThemeContext = createContext<FieldworkThemeContext | null>(null)

export function resolveTheme(preference: ThemePreference, systemDark: boolean): ResolvedTheme {
  return preference === 'system' ? (systemDark ? 'dark' : 'light') : preference
}

function themePreferenceFromStorage(): ThemePreference {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY)
    return stored === 'light' || stored === 'dark' || stored === 'system' ? stored : 'system'
  } catch {
    return 'system'
  }
}

function initialSystemDark(): boolean {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-color-scheme: dark)').matches
}

function persistThemePreference(preference: ThemePreference) {
  try {
    if (preference === 'system') window.localStorage.removeItem(THEME_STORAGE_KEY)
    else window.localStorage.setItem(THEME_STORAGE_KEY, preference)
  } catch {
    // Theme selection remains usable when privacy settings block storage.
  }
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<ThemePreference>(themePreferenceFromStorage)
  const [systemDark, setSystemDark] = useState(initialSystemDark)
  const resolvedTheme = resolveTheme(preference, systemDark)

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const update = (event: MediaQueryListEvent) => setSystemDark(event.matches)
    setSystemDark(media.matches)
    media.addEventListener?.('change', update)
    return () => media.removeEventListener?.('change', update)
  }, [])

  useEffect(() => {
    document.documentElement.dataset.theme = resolvedTheme
    document.documentElement.style.colorScheme = resolvedTheme
  }, [resolvedTheme])

  const value = useMemo<FieldworkThemeContext>(() => ({
    preference,
    resolvedTheme,
    setPreference: (next) => {
      setPreferenceState(next)
      persistThemePreference(next)
    },
  }), [preference, resolvedTheme])

  return (
    <ThemeContext.Provider value={value}>
      <Theme
        as="div"
        className="fieldwork-theme"
        theme={resolvedTheme === 'dark' ? 'g100' : 'white'}
      >
        {children}
      </Theme>
    </ThemeContext.Provider>
  )
}

export function useFieldworkTheme(): FieldworkThemeContext {
  const context = useContext(ThemeContext)
  if (!context) throw new Error('Fieldwork theme context is unavailable.')
  return context
}

export function ThemeControl({ id = 'fieldwork-theme' }: { id?: string }) {
  const { preference, setPreference } = useFieldworkTheme()
  const update = (event: ChangeEvent<HTMLSelectElement>) => {
    const next = event.target.value
    if (next === 'system' || next === 'light' || next === 'dark') setPreference(next)
  }

  return (
    <Select
      id={id}
      className="theme-control"
      labelText="Theme"
      value={preference}
      onChange={update}
      size="sm"
    >
      <SelectItem value="system" text="System" />
      <SelectItem value="light" text="Light" />
      <SelectItem value="dark" text="Dark" />
    </Select>
  )
}
