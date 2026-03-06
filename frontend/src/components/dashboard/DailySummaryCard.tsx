interface Props {
  data: Record<string, unknown>;
}

export function DailySummaryCard({ data }: Props) {
  const summary = (data?.summary ?? {}) as Record<string, unknown>;

  return (
    <div className="rounded-md border border-border bg-card p-6">
      <h2 className="mb-4 text-lg font-semibold">Daily Summary</h2>
      {Object.keys(summary).length === 0 ? (
        <p className="text-sm text-muted-foreground">No data for this date.</p>
      ) : (
        <div className="grid grid-cols-2 gap-3 text-sm">
          <Stat label="Steps" value={summary.steps as number} />
          <Stat label="Calories" value={summary.caloriesOut as number} />
          <Stat label="Resting HR" value={summary.restingHeartRate as number} unit="bpm" />
          <Stat label="Very Active" value={summary.veryActiveMinutes as number} unit="min" />
          <Stat label="Fairly Active" value={summary.fairlyActiveMinutes as number} unit="min" />
          <Stat label="Lightly Active" value={summary.lightlyActiveMinutes as number} unit="min" />
          <Stat label="Sedentary" value={summary.sedentaryMinutes as number} unit="min" />
        </div>
      )}
    </div>
  );
}

function Stat({
  label,
  value,
  unit = "",
}: {
  label: string;
  value: number | undefined;
  unit?: string;
}) {
  return (
    <div>
      <span className="text-muted-foreground">{label}</span>
      <div className="text-lg font-semibold">
        {value != null ? `${value.toLocaleString()}${unit ? ` ${unit}` : ""}` : "--"}
      </div>
    </div>
  );
}
