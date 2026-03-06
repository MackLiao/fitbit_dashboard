import { useState } from "react";
import { useAuth } from "@/hooks/useAuth";
import { useDailySummary } from "@/hooks/useIntradayData";
import { DeviceStatusCard } from "@/components/dashboard/DeviceStatusCard";
import { DailySummaryCard } from "@/components/dashboard/DailySummaryCard";
import { HeartRateChart } from "@/components/charts/HeartRateChart";
import { StepsChart } from "@/components/charts/StepsChart";
import { format } from "date-fns";

export function DashboardPage() {
  const { user } = useAuth();
  const [date, setDate] = useState(format(new Date(), "yyyy-MM-dd"));

  // The fitbit_user_id isn't on UserProfile; it comes from the backend user doc.
  // For now, use an empty string and rely on the backend to resolve the user's fitbit ID.
  const fitbitUserId = "";

  const { data: summaryData } = useDailySummary(fitbitUserId, date);

  if (!user) return null;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Dashboard</h1>
        <input
          type="date"
          value={date}
          onChange={(e) => setDate(e.target.value)}
          className="rounded-md border border-input bg-background px-3 py-1.5 text-sm"
        />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <DeviceStatusCard user={user} />
        <DailySummaryCard data={summaryData?.data ?? {}} />
      </div>

      {fitbitUserId && (
        <div className="grid gap-4 md:grid-cols-2">
          <HeartRateChart userId={fitbitUserId} date={date} />
          <StepsChart userId={fitbitUserId} date={date} />
        </div>
      )}

      {!user.has_fitbit && (
        <div className="rounded-md border border-border bg-card p-6 text-center">
          <p className="text-muted-foreground">
            No Fitbit account linked.{" "}
            <a href="/device-setup" className="text-primary hover:underline">
              Set up your device
            </a>{" "}
            to start collecting data.
          </p>
        </div>
      )}
    </div>
  );
}
