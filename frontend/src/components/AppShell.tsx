import { useState } from 'react'
import type { ReactNode } from 'react'

export type NavItem = { label: string; href: string }
export type WorkspaceOption = { value: string; label: string }

function Fieldmark() {
  return (
    <svg className="fieldmark" viewBox="0 0 34 34" aria-hidden="true">
      <path d="M5 25V9h14v16" fill="none" stroke="currentColor" strokeWidth="2.4" />
      <path d="M10 19h15V7h4v20H10" fill="none" stroke="currentColor" strokeWidth="2.4" />
      <path d="M15 13h5M15 17h5M15 21h5" stroke="currentColor" strokeWidth="2.1" />
    </svg>
  )
}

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
  const navigate = (href: string) => {
    setMenuOpen(false)
    onNavigate(href)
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
      <button
        type="button"
        className="mobile-menu-button"
        aria-expanded={menuOpen}
        aria-controls="fieldwork-mobile-nav"
        onClick={() => setMenuOpen((open) => !open)}
      >
        <span aria-hidden="true">☰</span> Menu
      </button>
      <aside className="sidebar">
        <div className="wordmark"><Fieldmark /><span>Fieldwork</span></div>
        <p className="sidebar-subtitle">Wearable research workspace</p>
        <label className="workspace-select-label" htmlFor="workspace-select">Workspace</label>
        <select id="workspace-select" value={workspaceValue} onChange={(event) => onWorkspaceChange(event.target.value)}>
          {workspaces.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        {navigation}
        <div className="account-box">
          <span className="account-email">{email}</span>
          <button type="button" className="text-button" onClick={onLogout}>Sign out</button>
        </div>
      </aside>
      {menuOpen ? (
        <div className="mobile-nav" id="fieldwork-mobile-nav" role="region" aria-label="Mobile workspace controls">
          <label htmlFor="mobile-workspace-select">Mobile workspace</label>
          <select id="mobile-workspace-select" value={workspaceValue} onChange={(event) => onWorkspaceChange(event.target.value)}>
            {workspaces.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
          {navigation}
          <div className="mobile-account"><span>{email}</span><button type="button" className="text-button" onClick={onLogout}>Sign out</button></div>
        </div>
      ) : null}
      <main className="main-content">
        <p className="demo-banner" role="status">Synthetic demonstration · records are test data, not clinical information.</p>
        {children}
      </main>
    </div>
  )
}
