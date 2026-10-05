import { ApiClient } from './client'
import type { ApiRequestOptions } from './client'
import type {
  AdminUser,
  AuditEvent,
  AvailableDateRange,
  CohortAvailableDateRange,
  CohortCoverage,
  CohortDateCoverage,
  CreatedInvitation,
  CurrentUser,
  DailyTrend,
  DescriptiveComparison,
  DetailDates,
  ExportReceipt,
  ExportResolution,
  Id,
  IntradayHeartRate,
  IntradaySteps,
  Invitation,
  InvitationAcceptance,
  JobReceipt,
  Membership,
  MembershipRole,
  MetricCoverage,
  MetricDateAvailability,
  MetricName,
  PatientParticipation,
  ProviderStatus,
  ResearchParticipant,
  ResearchStudy,
  RuntimeConfig,
  SleepSessions,
  SourceConnect,
  SourceStatus,
  Study,
} from './types'

type DateRange = { startDate: string; endDate: string }
type ScopeOptions = ApiRequestOptions
type ExportRequest = {
  participant_ids: Id[]
  start_date: string
  end_date: string
  measures: MetricName[]
  resolution: ExportResolution
}

const queryRange = ({ startDate, endDate }: DateRange) => ({ start_date: startDate, end_date: endDate })
const path = (value: string): string => encodeURIComponent(value)

export function createFieldworkApi(client: ApiClient) {
  return {
    runtime: (options?: ScopeOptions) => client.get<RuntimeConfig>('/runtime', undefined, options),
    me: (options?: ScopeOptions) => client.get<CurrentUser>('/auth/me', undefined, options),
    login: (email: string, password: string, options?: ScopeOptions) =>
      client.post<CurrentUser>('/auth/login', { email, password }, options),
    logout: (options?: ScopeOptions) => client.post<void>('/auth/logout', undefined, options),
    acceptInvitation: (token: string, password?: string, options?: ScopeOptions) =>
      client.post<InvitationAcceptance>('/invitations/accept', { token, password: password || null }, options),
    patient: {
      availableRange: (options?: ScopeOptions) => client.get<AvailableDateRange>('/patient/data/available-range', undefined, options),
      daily: (range: DateRange, options?: ScopeOptions) =>
        client.get<DailyTrend>('/patient/data/daily', queryRange(range), options),
      coverage: (range: DateRange, options?: ScopeOptions) =>
        client.get<MetricCoverage[]>('/patient/data/coverage', queryRange(range), options),
      dateCoverage: (range: DateRange, options?: ScopeOptions) =>
        client.get<MetricDateAvailability[]>('/patient/data/date-coverage', queryRange(range), options),
      comparison: (range: DateRange, metrics?: MetricName[], options?: ScopeOptions) =>
        client.get<DescriptiveComparison[]>('/patient/data/comparison', { ...queryRange(range), metrics }, options),
      detailDates: (metric: MetricName, range: DateRange, options?: ScopeOptions) =>
        client.get<DetailDates>('/patient/data/detail-dates', { metric, ...queryRange(range) }, options),
      steps: (localDate: string, options?: ScopeOptions) =>
        client.get<IntradaySteps>('/patient/data/intraday/steps', { local_date: localDate }, options),
      heartRate: (localDate: string, options?: ScopeOptions) =>
        client.get<IntradayHeartRate>('/patient/data/intraday/heart-rate', { local_date: localDate }, options),
      sleep: (range: DateRange, options?: ScopeOptions) =>
        client.get<SleepSessions>('/patient/data/sleep', queryRange(range), options),
      participation: (options?: ScopeOptions) => client.get<PatientParticipation[]>('/patient/participation', undefined, options),
      grantConsent: (enrollmentId: Id, documentVersion = 'demo-nonproduction-v1', options?: ScopeOptions) =>
        client.post<PatientParticipation>(`/patient/enrollments/${path(enrollmentId)}/consent`, {
          document_version: documentVersion,
        }, options),
      setSharing: (enrollmentId: Id, enabled: boolean, options?: ScopeOptions) =>
        client.post<PatientParticipation>(`/patient/enrollments/${path(enrollmentId)}/sharing`, { enabled }, options),
      withdraw: (enrollmentId: Id, options?: ScopeOptions) =>
        client.post<PatientParticipation>(`/patient/enrollments/${path(enrollmentId)}/withdraw`, undefined, options),
      providerStatus: (options?: ScopeOptions) => client.get<ProviderStatus>('/patient/providers/status', undefined, options),
      contributions: (options?: ScopeOptions) => client.get<JobReceipt[]>('/patient/contributions', undefined, options),
      contribution: (jobId: Id, options?: ScopeOptions) =>
        client.get<JobReceipt>(`/patient/jobs/${path(jobId)}`, undefined, options),
      sampleArchive: (options?: ScopeOptions) => client.download('/patient/contributions/sample', undefined, options),
      upload: async (file: File, options?: ScopeOptions) => {
        const form = new FormData()
        form.append('file', file, file.name)
        const response = await client.uploadWithStatus<JobReceipt>('/patient/contributions/upload', form, options)
        return { ...response.data, duplicate: response.status === 200 }
      },
      sources: (options?: ScopeOptions) => client.get<SourceStatus[]>('/patient/sources', undefined, options),
      authorizeGoogle: (options?: ScopeOptions) =>
        client.post<{ authorization_url: string }>('/patient/sources/google/authorize', undefined, options),
      connectMock: (options?: ScopeOptions) => client.post<SourceConnect>('/patient/sources/mock/connect', undefined, options),
      disconnect: (sourceId: Id, options?: ScopeOptions) =>
        client.post<SourceStatus>(`/patient/sources/${path(sourceId)}/disconnect`, undefined, options),
      sync: (sourceId: Id, options?: ScopeOptions) =>
        client.post<JobReceipt>(`/patient/sources/${path(sourceId)}/sync`, undefined, options),
    },
    research: {
      studies: (options?: ScopeOptions) => client.get<ResearchStudy[]>('/research/studies', undefined, options),
      participants: (studyId: Id, options?: ScopeOptions) =>
        client.get<ResearchParticipant[]>(`/research/studies/${path(studyId)}/participants`, undefined, options),
      cohortAvailableRange: (studyId: Id, participantIds?: Id[], options?: ScopeOptions) =>
        client.get<CohortAvailableDateRange>(
          `/research/studies/${path(studyId)}/cohort-available-range`,
          { participant_ids: participantIds },
          options,
        ),
      cohortCoverage: (studyId: Id, participantIds: Id[], startDate: string, endDate: string, options?: ScopeOptions) =>
        client.get<CohortCoverage[]>(
          `/research/studies/${path(studyId)}/cohort-coverage`,
          { participant_ids: participantIds, start_date: startDate, end_date: endDate },
          options,
        ),
      cohortDateCoverage: (studyId: Id, participantIds: Id[], startDate: string, endDate: string, options?: ScopeOptions) =>
        client.get<CohortDateCoverage[]>(
          `/research/studies/${path(studyId)}/cohort-date-coverage`,
          { participant_ids: participantIds, start_date: startDate, end_date: endDate },
          options,
        ),
      participantAvailableRange: (studyId: Id, participantId: Id, options?: ScopeOptions) =>
        client.get<AvailableDateRange>(
          `/research/studies/${path(studyId)}/participants/${path(participantId)}/available-range`,
          undefined,
          options,
        ),
      participantDaily: (studyId: Id, participantId: Id, range: DateRange, metrics?: MetricName[], options?: ScopeOptions) =>
        client.get<DailyTrend>(
          `/research/studies/${path(studyId)}/participants/${path(participantId)}/daily`,
          { ...queryRange(range), metrics },
          options,
        ),
      participantCoverage: (studyId: Id, participantId: Id, range: DateRange, options?: ScopeOptions) =>
        client.get<MetricCoverage[]>(
          `/research/studies/${path(studyId)}/participants/${path(participantId)}/coverage`,
          queryRange(range),
          options,
        ),
      participantDetailDates: (studyId: Id, participantId: Id, metric: MetricName, range: DateRange, options?: ScopeOptions) =>
        client.get<DetailDates>(
          `/research/studies/${path(studyId)}/participants/${path(participantId)}/detail-dates`,
          { metric, ...queryRange(range) },
          options,
        ),
      participantSteps: (studyId: Id, participantId: Id, localDate: string, options?: ScopeOptions) =>
        client.get<IntradaySteps>(
          `/research/studies/${path(studyId)}/participants/${path(participantId)}/intraday/steps`,
          { local_date: localDate },
          options,
        ),
      participantHeartRate: (studyId: Id, participantId: Id, localDate: string, options?: ScopeOptions) =>
        client.get<IntradayHeartRate>(
          `/research/studies/${path(studyId)}/participants/${path(participantId)}/intraday/heart-rate`,
          { local_date: localDate },
          options,
        ),
      participantSleep: (studyId: Id, participantId: Id, range: DateRange, options?: ScopeOptions) =>
        client.get<SleepSessions>(
          `/research/studies/${path(studyId)}/participants/${path(participantId)}/sleep`,
          queryRange(range),
          options,
        ),
      comparison: (studyId: Id, participantIds: Id[], range: DateRange, metrics?: MetricName[], options?: ScopeOptions) =>
        client.get<DescriptiveComparison[]>(
          `/research/studies/${path(studyId)}/comparison`,
          { participant_ids: participantIds, ...queryRange(range), metrics },
          options,
        ),
      exports: (studyId: Id, options?: ScopeOptions) =>
        client.get<ExportReceipt[]>(`/research/studies/${path(studyId)}/exports`, undefined, options),
      requestExport: (studyId: Id, request: ExportRequest, options?: ScopeOptions) =>
        client.post<ExportReceipt>(`/research/studies/${path(studyId)}/exports`, request, options),
      export: (exportId: Id, options?: ScopeOptions) => client.get<ExportReceipt>(`/research/exports/${path(exportId)}`, undefined, options),
      downloadExport: (exportId: Id, options?: ScopeOptions) =>
        client.download(`/research/exports/${path(exportId)}/download`, undefined, options),
    },
    admin: {
      studies: (options?: ScopeOptions) => client.get<Study[]>('/admin/studies', undefined, options),
      createStudy: (code: string, name: string, options?: ScopeOptions) =>
        client.post<Study>('/admin/studies', { code, name }, options),
      updateStudy: (studyId: Id, changes: Partial<Pick<Study, 'name' | 'is_active' | 'consent_version' | 'consent_text'>>, options?: ScopeOptions) =>
        client.patch<Study>(`/admin/studies/${path(studyId)}`, changes, options),
      users: (options?: ScopeOptions) => client.get<AdminUser[]>('/admin/users', undefined, options),
      setUserActive: (userId: Id, isActive: boolean, options?: ScopeOptions) =>
        client.patch<AdminUser>(`/admin/users/${path(userId)}`, { is_active: isActive }, options),
      invitations: (options?: ScopeOptions) => client.get<Invitation[]>('/admin/invitations', undefined, options),
      createInvitation: (
        email: string,
        role: MembershipRole,
        studyId: Id | null,
        expiresInHours: number,
        options?: ScopeOptions,
      ) => client.post<CreatedInvitation>('/admin/invitations', {
        email,
        role,
        study_id: studyId,
        expires_in_hours: expiresInHours,
      }, options),
      revokeInvitation: (invitationId: Id, options?: ScopeOptions) =>
        client.post<Invitation>(`/admin/invitations/${path(invitationId)}/revoke`, undefined, options),
      memberships: (options?: ScopeOptions) => client.get<Membership[]>('/admin/memberships', undefined, options),
      createMembership: (userId: Id, role: Exclude<MembershipRole, 'patient'>, studyId: Id | null, options?: ScopeOptions) =>
        client.post<Membership>('/admin/memberships', { user_id: userId, role, study_id: studyId }, options),
      updateMembership: (membershipId: Id, changes: { is_active?: boolean; role?: Exclude<MembershipRole, 'patient'> }, options?: ScopeOptions) =>
        client.patch<Membership>(`/admin/memberships/${path(membershipId)}`, changes, options),
      jobs: (options?: ScopeOptions) => client.get<JobReceipt[]>('/admin/jobs', undefined, options),
      retryJob: (jobId: Id, options?: ScopeOptions) => client.post<JobReceipt>(`/admin/jobs/${path(jobId)}/retry`, undefined, options),
      exports: (options?: ScopeOptions) => client.get<ExportReceipt[]>('/admin/exports', undefined, options),
      retryExport: (exportId: Id, options?: ScopeOptions) =>
        client.post<ExportReceipt>(`/admin/exports/${path(exportId)}/retry`, undefined, options),
      audits: (limit = 100, options?: ScopeOptions) => client.get<AuditEvent[]>('/admin/audits', { limit }, options),
    },
  }
}

export type FieldworkApi = ReturnType<typeof createFieldworkApi>
