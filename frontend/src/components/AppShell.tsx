import { Button, HeaderMenuButton, Select, SelectItem } from '@carbon/react'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import { ThemeControl } from '../design/Theme'
import { Fieldmark } from './Fieldmark'

export type NavItem = { label: string; href: string }
export type WorkspaceOption = { value: string; label: string }

export function AppShell({
  nav,
  activeHref,
  workspaceValue,
  workspaceName,
  workspaces,
  onWorkspaceChange,
  onNavigate,
  email,
  onLogout,
  children,
}: {
  nav: NavItem[]
  activeHref: string
  workspaceValue: string
  workspaceName: string
  workspaces: WorkspaceOption[]
  onWorkspaceChange: (value: string) => void
  onNavigate: (href: string) => void
  email: string
  onLogout: () => void
  children: ReactNode
}) {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  const main = useRef<HTMLElement>(null)

  const closeMenu = (returnFocus = false) => {
    setMenuOpen(false)
    if (returnFocus) queueMicrotask(() => menuButton.current?.focus())
  }

  useEffect(() => {
    if (!menuOpen) return undefined
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        closeMenu(true)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [menuOpen])

  const focusMain = () => main.current?.focus()
  const navigate = (href: string) => {
    closeMenu()
    onNavigate(href)
    focusMain()
  }

  const navigation = (
    <nav aria-label={`${workspaceName} workspace`}>
      {nav.map((item) => (
        <a
          key={item.href}
          href={item.href}
          aria-current={item.href === activeHref ? 'page' : undefined}
          onClick={(event) => {
            event.preventDefault()
            navigate(item.href)
          }}
        >
          {item.label}
        </a>
      ))}
    </nav>
  )

  return (
    <div className="app-frame">
      <a
        className="skip-link"
        href="#fieldwork-main"
        onClick={(event) => {
          event.preventDefault()
          focusMain()
        }}
      >
        Skip to main content
      </a>
      <header className="mobile-header">
        <div className="wordmark"><Fieldmark /><span>Fieldwork</span></div>
        <HeaderMenuButton
          ref={menuButton}
          aria-label="Menu"
          aria-controls="fieldwork-mobile-nav"
          aria-expanded={menuOpen}
          isActive={menuOpen}
          isCollapsible
          onClick={() => setMenuOpen((open) => !open)}
        />
      </header>
      <aside className="sidebar">
        <div className="wordmark"><Fieldmark /><span>Fieldwork</span></div>
        <p className="sidebar-subtitle">Wearable research workspace</p>
        <Select
          id="workspace-select"
          className="workspace-select"
          labelText="Workspace"
          value={workspaceValue}
          onChange={(event) => onWorkspaceChange(event.target.value)}
          size="sm"
        >
          {workspaces.map((option) => <SelectItem key={option.value} value={option.value} text={option.label} />)}
        </Select>
        {navigation}
        <div className="account-box">
          <span className="account-email">{email}</span>
          <ThemeControl id="fieldwork-sidebar-theme" />
          <Button kind="tertiary" size="sm" onClick={onLogout}>Sign out</Button>
        </div>
      </aside>
      {menuOpen ? (
        <section className="mobile-nav" id="fieldwork-mobile-nav" role="region" aria-label="Mobile workspace controls">
          <Select
            id="mobile-workspace-select"
            labelText="Mobile workspace"
            value={workspaceValue}
            onChange={(event) => onWorkspaceChange(event.target.value)}
            size="sm"
          >
            {workspaces.map((option) => <SelectItem key={option.value} value={option.value} text={option.label} />)}
          </Select>
          {navigation}
          <div className="mobile-account">
            <span>{email}</span>
            <ThemeControl id="fieldwork-mobile-theme" />
            <Button kind="tertiary" size="sm" onClick={onLogout}>Sign out</Button>
          </div>
        </section>
      ) : null}
      <main id="fieldwork-main" ref={main} className="main-content" tabIndex={-1}>
        <p className="demo-banner" role="status">Synthetic demonstration · records are test data, not clinical information.</p>
        {children}
      </main>
    </div>
  )
}
