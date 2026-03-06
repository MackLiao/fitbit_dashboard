export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface UserProfile {
  username: string;
  email: string;
  admin: boolean;
  device_id: string;
  has_fitbit: boolean;
  trial_start_time: string | null;
  device_info: DeviceInfo | null;
}

export interface DeviceInfo {
  id: string;
  type: string;
  deviceVersion: string;
  battery: string;
  batteryLevel: number;
  lastSyncTime: string | null;
  mac: string;
}

export interface UserListItem {
  username: string;
  device_id: string;
  trial_start_time: string | null;
  last_sync_time: string | null;
  battery_level: number | null;
  battery: string;
  steps: number | null;
  distance: number | null;
  resting_heart_rate: number | null;
  sedentary_minutes: number | null;
  lightly_active_minutes: number | null;
  fairly_active_minutes: number | null;
  very_active_minutes: number | null;
  daily_check: boolean;
}

export interface IntradayResponse {
  user_id: string;
  date: string;
  collection: string;
  data: Record<string, unknown>;
}

export interface DailySummaryResponse {
  user_id: string;
  date: string;
  data: Record<string, unknown>;
}

export interface SleepResponse {
  user_id: string;
  date: string;
  data: Record<string, unknown>;
}

export interface DeviceStatus {
  username: string;
  device_id: string;
  battery_level: number | null;
  battery: string;
  last_sync_time: string | null;
  device_version: string;
  low_battery: boolean;
  no_sync: boolean;
}
