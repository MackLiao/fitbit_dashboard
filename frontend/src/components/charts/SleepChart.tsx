import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from "recharts";
import { useSleepData } from "@/hooks/useIntradayData";

interface Props {
  userId: string;
  date: string;
}

export function SleepChart({ userId, date }: Props) {
  const { data, isLoading } = useSleepData(userId, date);

  const sleepRecords = ((data?.data as Record<string, unknown>)?.sleep ?? []) as Record<string, unknown>[];
  const mainSleep = sleepRecords.find((s) => s.isMainSleep);

  if (isLoading) {
    return (
      <div className="rounded-md border border-border bg-card p-6">
        <h2 className="mb-4 text-lg font-semibold">Sleep</h2>
        <p className="text-sm text-muted-foreground">Loading...</p>
      </div>
    );
  }

  if (!mainSleep) {
    return (
      <div className="rounded-md border border-border bg-card p-6">
        <h2 className="mb-4 text-lg font-semibold">Sleep</h2>
        <p className="text-sm text-muted-foreground">No sleep data for this date.</p>
      </div>
    );
  }

  const chartData = [
    { stage: "Awake", minutes: (mainSleep.minutesAwake as number) ?? 0 },
    { stage: "Light", minutes: ((mainSleep as Record<string, unknown>).levels as Record<string, unknown>)?.summary ? 0 : 0 },
    { stage: "Asleep", minutes: (mainSleep.minutesAsleep as number) ?? 0 },
  ];

  return (
    <div className="rounded-md border border-border bg-card p-6">
      <h2 className="mb-4 text-lg font-semibold">Sleep</h2>
      <div className="mb-4 grid grid-cols-3 gap-2 text-center text-sm">
        <div>
          <div className="text-muted-foreground">Efficiency</div>
          <div className="text-lg font-semibold">{mainSleep.efficiency as number}%</div>
        </div>
        <div>
          <div className="text-muted-foreground">Time in Bed</div>
          <div className="text-lg font-semibold">{mainSleep.timeInBed as number} min</div>
        </div>
        <div>
          <div className="text-muted-foreground">Asleep</div>
          <div className="text-lg font-semibold">{mainSleep.minutesAsleep as number} min</div>
        </div>
      </div>
      <ResponsiveContainer width="100%" height={150}>
        <BarChart data={chartData} layout="vertical">
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis type="number" tick={{ fontSize: 11 }} />
          <YAxis type="category" dataKey="stage" tick={{ fontSize: 11 }} width={50} />
          <Tooltip />
          <Bar dataKey="minutes" fill="#7c3aed" radius={[0, 2, 2, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
