export type Id = string
export type CalendarDate = string
export type Instant = string

export type MembershipRole = 'admin' | 'researcher' | 'patient'
export type MetricName = 'steps' | 'heart_rate' | 'sleep'
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type JobKind = 'import_archive' | 'sync_source'
export type ExportResolution = 'daily' | 'detail'
export type SyntheticStatus = 'synthetic' | 'non_synthetic' | 'mixed'

export type RoleAssignment = {
  role: MembershipRole
  study_id: Id | null
  study_code: string | null
}

export type CurrentUser = {
  id: Id
  email: string
  roles: RoleAssignment[]
  participant_id: Id | null
  csrf_token: string
}

export type RuntimeConfig = {
  demo_mode: boolean
  mock_provider_available: boolean
  live_google_available: boolean
  synthetic_archive_import_available: boolean
}

export type ResearchStudy = { id: Id; code: string }
export type ResearchParticipant = { id: Id; participant_code: string }

export type AvailableDateRange = {
  daily_first_date: CalendarDate | null
  daily_last_date: CalendarDate | null
  raw_first_date: CalendarDate | null
  raw_last_date: CalendarDate | null
  time_basis: string
  availability_meaning: string
}

export type CohortAvailableDateRange = AvailableDateRange & { participant_count: number }

export type DailyTrendRow = {
  local_date: CalendarDate
  metric: MetricName
  value_integer: number | null
  value_decimal: string | null
  observed_count: number | null
  raw_observation_count: number | null
  provenance: string
  conflict_count: number
  summary_revision_id: Id
}

export type DailyTrend = {
  rows: DailyTrendRow[]
  units: Record<string, string>
  aggregation: Record<string, string>
  time_basis: string
  observation_availability: string
  missing_convention: string
}

export type MetricCoverage = {
  metric: MetricName
  first_date: CalendarDate
  last_date: CalendarDate
  available_days: number
  raw_detail_days: number
  raw_detail_session_count: number | null
  availability_meaning: string
}

export type MetricDateAvailability = {
  local_date: CalendarDate
  metric: MetricName
  daily_available: boolean
  raw_detail_available: boolean
  raw_detail_session_count: number | null
  provenance: string | null
}

export type CohortCoverage = {
  participant_id: Id
  participant_code: string
  coverage: MetricCoverage[]
}

export type CohortDateCoverage = {
  participant_id: Id
  participant_code: string
  rows: MetricDateAvailability[]
  availability_meaning: string
}

export type DetailDates = {
  metric: MetricName
  local_dates: CalendarDate[]
  time_basis: string
  observation_availability: string
}

export type IntradayStepsRow = {
  start_time_utc: Instant
  end_time_utc: Instant
  start_offset_seconds: number
  end_offset_seconds: number
  count: number
}

export type IntradaySteps = {
  local_date: CalendarDate
  rows: IntradayStepsRow[]
  original_observation_count: number
  units: Record<string, string>
  aggregation: string
  provenance: string | null
  time_basis: string
  missing_convention: string
}

export type IntradayHeartRateRow = {
  sample_time_utc: Instant
  offset_seconds: number
  beats_per_minute: string
}

export type IntradayHeartRate = {
  local_date: CalendarDate
  rows: IntradayHeartRateRow[]
  original_observation_count: number
  units: Record<string, string>
  aggregation: string
  provenance: string | null
  time_basis: string
  missing_convention: string
}

export type SleepStage = {
  position: number
  start_time_utc: Instant
  end_time_utc: Instant
  start_offset_seconds: number
  end_offset_seconds: number
  stage_type: string
}

export type SleepSession = {
  session_revision_id: Id
  contributing_revision_ids: Id[]
  end_local_date: CalendarDate
  start_time_utc: Instant
  end_time_utc: Instant
  start_offset_seconds: number
  end_offset_seconds: number
  sleep_type: string
  processed: boolean
  stages_status: string
  asleep_minutes: string | null
  provenance: string
  synthetic: boolean | null
  synthetic_status: SyntheticStatus
  stages: SleepStage[]
}

export type SleepSessions = {
  rows: SleepSession[]
  units: Record<string, string>
  aggregation: string
  time_basis: string
  missing_convention: string
}

export type DescriptiveComparison = {
  participant_id: Id
  participant_code: string
  metric: MetricName
  available_days: number
  value_days: number
  value_integer: number | null
  value_decimal: string | null
  session_count: number | null
  aggregation: string
  units: string
  provenance: string[]
  synthetic_status: SyntheticStatus
  time_basis: string
  observation_availability: string
  missing_convention: string
}

export type JobReceipt = {
  id: Id
  kind: JobKind
  status: JobStatus
  attempt_count: number
  max_attempts: number
  created_at: Instant
  completed_at: Instant | null
  failure_code: string | null
  failure_detail: string | null
  result_counts: Record<string, number>
}

export type ProviderStatus = {
  demo_mode: boolean
  mock_available: boolean
  live_google_available: boolean
  synthetic_notice: string
}

export type SourceStatus = {
  granted_metrics?: MetricName[]
  backfill_complete?: boolean | null
  history_next_date?: string | null
  id: Id
  provider: 'mock' | 'google_health'
  is_mock: boolean
  status: 'active' | 'disconnected' | 'error'
  next_sync_at: Instant | null
  last_synced_at: Instant | null
  last_error_code: string | null
  disconnected_at: Instant | null
}

export type SourceConnect = { source: SourceStatus; job: JobReceipt }

export type PatientParticipation = {
  real_consent_available?: boolean
  offered_consent_version?: string | null
  offered_consent_text?: string | null
  enrollment_id: Id
  study_id: Id
  study_code: string
  study_name: string
  status: 'pending_consent' | 'active' | 'withdrawn'
  is_eligible: boolean
  sharing_enabled: boolean
  consent_status: 'granted' | 'withdrawn' | null
  consent_document_version: string | null
  demo_consent_available: boolean
  consent_notice: string
}

export type ExportReceipt = {
  id: Id
  study_id: Id
  requested_start_date: CalendarDate
  requested_end_date: CalendarDate
  measures: MetricName[]
  resolution: ExportResolution
  participant_count: number
  status: JobStatus
  attempt_count: number
  max_attempts: number
  created_at: Instant
  completed_at: Instant | null
  failure_code: string | null
  failure_detail: string | null
  warnings: string[]
  result_counts: Record<string, number>
}

export type Study = {
  consent_version?: string | null
  consent_text?: string | null
  id: Id
  code: string
  name: string
  is_active: boolean
  created_at: Instant
}

export type AdminUser = { id: Id; email: string; is_active: boolean; created_at: Instant }

export type Invitation = {
  id: Id
  email: string
  role: MembershipRole
  study_id: Id | null
  expires_at: Instant
  accepted_at: Instant | null
  revoked_at: Instant | null
  created_at: Instant
}

export type CreatedInvitation = Invitation & { token: string; acceptance_url: string }

export type Membership = {
  id: Id
  user_id: Id
  study_id: Id | null
  role: MembershipRole
  is_active: boolean
  created_at: Instant
}

export type AuditEvent = {
  id: Id
  actor_user_id: Id | null
  study_id: Id | null
  event_type: string
  target_type: string
  target_id: Id | null
  created_at: Instant
}

export type InvitationAcceptance = {
  account_created: boolean
  requires_login: boolean
  email: string
  enrollment_id: Id | null
  participant_code: string | null
  csrf_token: string | null
}
