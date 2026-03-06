import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from "recharts";
import { useIntradayData } from "@/hooks/useIntradayData";

interface Props {
  userId: string;
  date: string;
}

export function CaloriesChart({ userId, date }: Props) {
  const { data, isLoading } = useIntradayData("intradayCalories", userId, date);

  const chartData = aggregateByHour(data?.data ?? {});

  return (
    <div className="rounded-md border border-border bg-card p-6">
      <h2 className="mb-4 text-lg font-semibold">Calories</h2>
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading...</p>
      ) : chartData.length === 0 ? (
        <p className="text-sm text-muted-foreground">No calorie data for this date.</p>
      ) : (
        <ResponsiveContainer width="100%" height={250}>
          <BarChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="hour" tick={{ fontSize: 11 }} />
            <YAxis tick={{ fontSize: 11 }} />
            <Tooltip />
            <Bar dataKey="calories" fill="#f59e0b" radius={[2, 2, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}

function aggregateByHour(data: Record<string, unknown>): { hour: string; calories: number }[] {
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
    .map(([hour, calories]) => ({ hour: `${hour}:00`, calories: Math.round(calories * 100) / 100 }));
}
