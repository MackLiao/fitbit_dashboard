import { describe, expect, it, vi } from 'vitest'

import { ApiClient } from './client'
import { createFieldworkApi } from './fieldwork'

describe('Fieldwork API bindings', () => {
  it('uses repeated participant query values for an authorized cohort request', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    )
    const api = createFieldworkApi(new ApiClient({ fetchImpl }))

    await api.research.cohortDateCoverage('study-1', ['participant-a', 'participant-b'], '2026-03-02', '2026-03-08')

    expect(fetchImpl.mock.calls[0]?.[0]).toBe(
      '/api/research/studies/study-1/cohort-date-coverage?participant_ids=participant-a&participant_ids=participant-b&start_date=2026-03-02&end_date=2026-03-08',
    )
  })

  it('uses the actual multipart upload route and leaves the content type to the browser', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ id: 'job', status: 'queued' }), {
        status: 202,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = new ApiClient({ fetchImpl })
    client.setCsrfToken('csrf')
    const api = createFieldworkApi(client)
    const archive = new File(['fixture'], 'fieldwork.zip', { type: 'application/zip' })

    const result = await api.patient.upload(archive)

    const request = fetchImpl.mock.calls[0]?.[1]
    expect(fetchImpl.mock.calls[0]?.[0]).toBe('/api/patient/contributions/upload')
    expect(request?.body).toBeInstanceOf(FormData)
    expect(new Headers(request?.headers).has('Content-Type')).toBe(false)
    expect(result.duplicate).toBe(false)
  })
})
