import { RadioButton, RadioButtonGroup } from '@carbon/react'

import type { MetricName } from '../api/types'

const allMetrics: MetricName[] = ['steps', 'heart_rate', 'sleep']

export function metricLabel(metric: MetricName): string {
  return metric === 'heart_rate' ? 'Heart rate' : metric[0]?.toUpperCase() + metric.slice(1)
}

export function MetricSelector({
  id,
  label,
  value,
  onChange,
  metrics = allMetrics,
}: {
  id: string
  label: string
  value: MetricName
  onChange: (metric: MetricName) => void
  metrics?: MetricName[]
}) {
  return (
    <RadioButtonGroup
      className="metric-selector"
      legendText={label}
      name={id}
      orientation="horizontal"
      valueSelected={value}
      onChange={(selection) => onChange(selection as MetricName)}
    >
      {metrics.map((metric) => (
        <RadioButton id={`${id}-${metric}`} key={metric} labelText={metricLabel(metric)} value={metric} />
      ))}
    </RadioButtonGroup>
  )
}
