import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ThemeProvider } from '../design/Theme'
import { AppShell } from './AppShell'

function renderShell() {
  const onNavigate = vi.fn()
  render(
    <ThemeProvider>
      <AppShell
        nav={[{ label: 'Overview', href: '/overview' }, { label: 'Data', href: '/data' }]}
        activeHref="/overview"
        workspaceValue="study-1"
        workspaceName="Research"
        workspaces={[{ value: 'study-1', label: 'DEMO' }]}
        onWorkspaceChange={() => undefined}
        onNavigate={onNavigate}
        email="researcher@example.test"
        onLogout={() => undefined}
      >
        <h1>Workspace overview</h1>
      </AppShell>
    </ThemeProvider>,
  )
  return { onNavigate }
}

describe('AppShell mobile navigation', () => {
  it('opens with the menu control, closes on Escape, and restores focus to that control', async () => {
    const user = userEvent.setup()
    renderShell()

    const menu = screen.getByRole('button', { name: 'Menu' })
    await user.click(menu)
    expect(screen.getByRole('region', { name: 'Mobile workspace controls' })).toBeVisible()

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: 'Mobile workspace controls' })).not.toBeInTheDocument()
    expect(menu).toHaveFocus()
  })

  it('closes the temporary navigation, activates the selected route, and focuses main content', async () => {
    const user = userEvent.setup()
    const { onNavigate } = renderShell()

    await user.click(screen.getByRole('button', { name: 'Menu' }))
    const mobileNavigation = within(screen.getByRole('region', { name: 'Mobile workspace controls' }))
    await user.click(mobileNavigation.getByRole('link', { name: 'Data' }))

    expect(onNavigate).toHaveBeenCalledWith('/data')
    expect(screen.queryByRole('region', { name: 'Mobile workspace controls' })).not.toBeInTheDocument()
    expect(screen.getByRole('main')).toHaveFocus()
  })

  it('provides a working skip link and removes closed mobile navigation from the focusable tree', async () => {
    const user = userEvent.setup()
    renderShell()

    await user.click(screen.getByRole('button', { name: 'Menu' }))
    expect(within(screen.getByRole('region', { name: 'Mobile workspace controls' })).getByRole('link', { name: 'Data' })).toBeVisible()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: 'Mobile workspace controls' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Skip to main content' }))
    expect(screen.getByRole('main')).toHaveFocus()
  })
})
