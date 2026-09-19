import { createContext, useContext } from 'react'

import type { FieldworkApi } from './fieldwork'

const ApiContext = createContext<FieldworkApi | null>(null)

export const ApiProvider = ApiContext.Provider

export function useApi(): FieldworkApi {
  const api = useContext(ApiContext)
  if (!api) throw new Error('Fieldwork API context is unavailable.')
  return api
}
