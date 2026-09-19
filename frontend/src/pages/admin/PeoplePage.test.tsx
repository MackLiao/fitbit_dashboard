import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'

import { AdminPeoplePage } from './PeoplePage'

describe('AdminPeoplePage global administrator scope', () => {
  it('clears and disables a study when either form changes to administrator', async () => {
    const createInvitation = vi.fn().mockResolvedValue({})
    const createMembership = vi.fn().mockResolvedValue({})
    const api = {
      admin: {
        users: vi.fn().mockResolvedValue([{ id: 'user', email: 'review@example.test', is_active: true, created_at: '2026-03-08T00:00:00Z' }]),
        studies: vi.fn().mockResolvedValue([{ id: 'study', code: 'STUDY', name: 'Study', is_active: true, created_at: '2026-03-08T00:00:00Z' }]),
        invitations: vi.fn().mockResolvedValue([]),
        memberships: vi.fn().mockResolvedValue([]),
        createInvitation,
        createMembership,
      },
    } as unknown as FieldworkApi
    render(<ApiProvider value={api}><AdminPeoplePage /></ApiProvider>)
    await screen.findByRole('option', { name: 'review@example.test' })

    const invite = screen.getByRole('heading', { name: 'Invite a person' }).closest('form')!
    const inviteSelects = within(invite).getAllByRole('combobox')
    fireEvent.change(inviteSelects[0]!, { target: { value: 'researcher' } })
    fireEvent.change(inviteSelects[1]!, { target: { value: 'study' } })
    fireEvent.change(inviteSelects[0]!, { target: { value: 'admin' } })
    expect(inviteSelects[1]).toBeDisabled()
    fireEvent.change(within(invite).getByLabelText('Email'), { target: { value: 'admin@example.test' } })
    fireEvent.submit(invite)
    expect(createInvitation).toHaveBeenCalledWith('admin@example.test', 'admin', null, 72)

    const membership = screen.getByRole('heading', { name: 'Assign existing staff access' }).closest('form')!
    const membershipSelects = within(membership).getAllByRole('combobox')
    fireEvent.change(membershipSelects[0]!, { target: { value: 'user' } })
    fireEvent.change(membershipSelects[2]!, { target: { value: 'study' } })
    fireEvent.change(membershipSelects[1]!, { target: { value: 'admin' } })
    expect(membershipSelects[2]).toBeDisabled()
    fireEvent.submit(membership)
    expect(createMembership).toHaveBeenCalledWith('user', 'admin', null)
  })
})
