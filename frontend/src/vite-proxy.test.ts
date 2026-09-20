// @vitest-environment node
import { describe, expect, it } from 'vitest'

import { apiProxyTarget } from '../vite.config'

describe('native Vite proxy configuration', () => {
  it('keeps the reviewed API port by default and allows an isolated override', () => {
    expect(apiProxyTarget({})).toBe('http://127.0.0.1:8000')
    expect(apiProxyTarget({ VITE_API_PROXY_TARGET: 'http://127.0.0.1:8010' })).toBe(
      'http://127.0.0.1:8010',
    )
  })
})
