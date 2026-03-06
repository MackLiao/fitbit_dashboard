import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from "recharts";
import { useIntradayData } from "@/hooks/useIntradayData";

interface Props {
  userId: string;
  date: string;
}

export function StepsChart({ userId, date }: Props) {
  const { data, isLoading } = useIntradayData("intradayStep", userId, date);

  // Aggregate by hour
  const chartData = aggregateByHour(data?.data ?? {});

  return (
    <div className="rounded-md border border-border bg-card p-6">
      <h2 className="mb-4 text-lg font-semibold">Steps</h2>
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading...</p>
      ) : chartData.length === 0 ? (
        <p className="text-sm text-muted-foreground">No step data for this date.</p>
      ) : (
        <ResponsiveContainer width="100%" height={250}>
          <BarChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="hour" tick={{ fontSize: 11 }} />
            <YAxis tick={{ fontSize: 11 }} />
            <Tooltip />
            <Bar dataKey="steps" fill="#2563eb" radius={[2, 2, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}

function aggregateByHour(data: Record<string, unknown>): { hour: string; steps: number }[] {
  const hourly: Record<string, number> = {};

  for (const val of Object.values(data)) {
    if (typeof val === "object" && val && "dataset" in val) {
      const dataset = (val as { dataset: { time: string; value: number }[] }).dataset;
      for (const point of dataset) {
        const hour = point.time.slice(0, 2);
        hourly[hour] = (hourly[hour] ?? 0) + point.value;
      }
    }
  }

  return Object.entries(hourly)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([hour, steps]) => ({ hour: `${hour}:00`, steps }));
}
