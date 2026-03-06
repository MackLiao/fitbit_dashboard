import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from "recharts";
import { useIntradayData } from "@/hooks/useIntradayData";

interface Props {
  userId: string;
  date: string;
}

export function HeartRateChart({ userId, date }: Props) {
  const { data, isLoading } = useIntradayData("intradayHeart", userId, date);

  const chartData = extractIntraday(data?.data ?? {});

  return (
    <div className="rounded-md border border-border bg-card p-6">
      <h2 className="mb-4 text-lg font-semibold">Heart Rate</h2>
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading...</p>
      ) : chartData.length === 0 ? (
        <p className="text-sm text-muted-foreground">No heart rate data for this date.</p>
      ) : (
        <ResponsiveContainer width="100%" height={250}>
          <LineChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="time" tick={{ fontSize: 11 }} interval={59} />
            <YAxis domain={[40, 200]} tick={{ fontSize: 11 }} />
            <Tooltip />
            <Line type="monotone" dataKey="value" stroke="#dc2626" dot={false} strokeWidth={1.5} />
          </LineChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}

function extractIntraday(data: Record<string, unknown>): { time: string; value: number }[] {
  for (const val of Object.values(data)) {
    if (typeof val === "object" && val && "dataset" in val) {
      const dataset = (val as { dataset: { time: string; value: number }[] }).dataset;
      return dataset
        .filter((d) => d.value > 0)
        .map((d) => ({ time: d.time.slice(0, 5), value: d.value }));
    }
  }
  return [];
}
