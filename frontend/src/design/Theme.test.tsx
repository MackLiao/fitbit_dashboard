import { useState } from 'react'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  THEME_STORAGE_KEY,
  ThemeControl,
  ThemeProvider,
  resolveTheme,
  useFieldworkTheme,
} from './Theme'

type MediaListener = (event: MediaQueryListEvent) => void

function installColorScheme(initialDark: boolean) {
  let matches = initialDark
  const listeners = new Set<MediaListener>()
  const media = {
    get matches() { return matches },
    media: '(prefers-color-scheme: dark)',
    onchange: null,
    addEventListener: (_type: string, listener: MediaListener) => listeners.add(listener),
    removeEventListener: (_type: string, listener: MediaListener) => listeners.delete(listener),
    addListener: (listener: MediaListener) => listeners.add(listener),
    removeListener: (listener: MediaListener) => listeners.delete(listener),
    dispatchEvent: () => true,
  }
  vi.stubGlobal('matchMedia', vi.fn(() => media))
  return {
    setDark(next: boolean) {
      matches = next
      for (const listener of listeners) listener({ matches: next } as MediaQueryListEvent)
    },
  }
}

function ThemeProbe() {
  const { preference, resolvedTheme } = useFieldworkTheme()
  return <output>{`${preference}:${resolvedTheme}`}</output>
}

function createStorage(): Storage {
  const values = new Map<string, string>()
  return {
    get length() { return values.size },
    clear: () => values.clear(),
    getItem: (key) => values.get(key) ?? null,
    key: (index) => [...values.keys()][index] ?? null,
    removeItem: (key) => { values.delete(key) },
    setItem: (key, value) => { values.set(key, String(value)) },
  }
}

let storage: Storage

beforeEach(() => {
  storage = createStorage()
  vi.stubGlobal('localStorage', storage)
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.documentElement.removeAttribute('data-theme')
})

describe('Fieldwork theme', () => {
  it('follows the system color scheme when no saved preference exists and responds to system changes', () => {
    const colorScheme = installColorScheme(false)
    render(<ThemeProvider><ThemeProbe /></ThemeProvider>)

    expect(screen.getByRole('status')).toHaveTextContent('system:light')
    expect(document.documentElement).toHaveAttribute('data-theme', 'light')

    act(() => colorScheme.setDark(true))
    expect(screen.getByRole('status')).toHaveTextContent('system:dark')
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark')
  })

  it('uses an explicit preference until the person returns to System', async () => {
    const user = userEvent.setup()
    const colorScheme = installColorScheme(true)
    render(<ThemeProvider><ThemeControl /><ThemeProbe /></ThemeProvider>)

    await user.selectOptions(screen.getByLabelText('Theme'), 'light')
    expect(screen.getByRole('status')).toHaveTextContent('light:light')
    expect(document.documentElement).toHaveAttribute('data-theme', 'light')
    expect(storage.getItem(THEME_STORAGE_KEY)).toBe('light')

    act(() => colorScheme.setDark(false))
    expect(screen.getByRole('status')).toHaveTextContent('light:light')

    await user.selectOptions(screen.getByLabelText('Theme'), 'system')
    expect(screen.getByRole('status')).toHaveTextContent('system:light')
    expect(storage.getItem(THEME_STORAGE_KEY)).toBeNull()
  })

  it('keeps rendering when browser storage is unavailable', () => {
    installColorScheme(false)
    vi.stubGlobal('localStorage', {
      getItem: () => { throw new Error('blocked') },
      removeItem: () => { throw new Error('blocked') },
      setItem: () => { throw new Error('blocked') },
    })

    render(<ThemeProvider><ThemeControl /><ThemeProbe /></ThemeProvider>)

    expect(screen.getByLabelText('Theme')).toBeVisible()
    expect(screen.getByRole('status')).toHaveTextContent('system:light')
  })

  it('does not remount authenticated content when the presentation preference changes', async () => {
    const user = userEvent.setup()
    installColorScheme(false)
    function AuthenticatedProbe() {
      const [note, setNote] = useState('DEMO')
      return <label>Current study<input value={note} onChange={(event) => setNote(event.target.value)} /></label>
    }

    render(<ThemeProvider><ThemeControl /><AuthenticatedProbe /></ThemeProvider>)
    const study = screen.getByLabelText('Current study')
    await user.clear(study)
    await user.type(study, 'LONG-STUDY-CODE')
    await user.selectOptions(screen.getByLabelText('Theme'), 'dark')

    expect(screen.getByLabelText('Current study')).toHaveValue('LONG-STUDY-CODE')
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark')
  })

  it('resolves system, light, and dark preferences deterministically', () => {
    expect(resolveTheme('system', false)).toBe('light')
    expect(resolveTheme('system', true)).toBe('dark')
    expect(resolveTheme('light', true)).toBe('light')
    expect(resolveTheme('dark', false)).toBe('dark')
  })
})
