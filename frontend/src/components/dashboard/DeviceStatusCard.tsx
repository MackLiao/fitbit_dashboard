import type { UserProfile } from "@/types";

interface Props {
  user: UserProfile;
}

export function DeviceStatusCard({ user }: Props) {
  const info = user.device_info;

  return (
    <div className="rounded-md border border-border bg-card p-6">
      <h2 className="mb-4 text-lg font-semibold">Device Status</h2>
      <div className="space-y-2 text-sm">
        <Row label="Device ID" value={user.device_id || "Not set"} />
        <Row label="Trial Start" value={user.trial_start_time?.split("T")[0] ?? "N/A"} />
        {info && (
          <>
            <Row label="Model" value={info.deviceVersion} />
            <Row
              label="Battery"
              value={`${info.battery} (${info.batteryLevel}%)`}
              alert={info.batteryLevel < 10}
            />
            <Row
              label="Last Sync"
              value={info.lastSyncTime ? new Date(info.lastSyncTime).toLocaleString() : "Never"}
            />
          </>
        )}
      </div>
    </div>
  );
}

function Row({
  label,
  value,
  alert = false,
}: {
  label: string;
  value: string;
  alert?: boolean;
}) {
  return (
    <div className="flex justify-between">
      <span className="text-muted-foreground">{label}</span>
      <span className={alert ? "font-medium text-destructive" : ""}>{value}</span>
    </div>
  );
}
