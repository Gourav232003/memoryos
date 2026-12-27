import { useState, type ReactNode } from 'react'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { number, shortDate } from '../lib/format'

export interface Series {
  key: string
  label: string
  colour: string
}
type Row = { date: string } & Record<string, number | string>

const tick = { fill: '#8b8c8a', fontSize: 12 }

function Tip({ active, payload, label, series }: { active?: boolean; payload?: { payload: Row }[]; label?: string; series: Series[] }) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload
  return (
    <div className="glass rounded-lg px-3 py-2 text-sm shadow-lg">
      <p className="text-faint mb-1">{shortDate(String(label))}</p>
      {series.map((s) => (
        <p key={s.key} className="flex items-center gap-2">
          <span className="size-2 rounded-sm" style={{ background: s.colour }} />
          <span className="text-soft">{s.label}</span>
          <span className="ml-auto pl-4 font-medium tabular-nums">{number(Number(row[s.key]))}</span>
        </p>
      ))}
    </div>
  )
}

/** Chart with a legend and the same numbers as a table. */
export function ChartPanel({ title, note, series, rows, kind }: { title: string; note?: ReactNode; series: Series[]; rows: Row[]; kind: 'area' | 'bars' }) {
  const [table, setTable] = useState(false)
  const common = { data: rows, margin: { top: 8, right: 8, bottom: 0, left: -18 } }
  const axes = [
    <CartesianGrid key="g" vertical={false} stroke="#2a2c30" />,
    <XAxis key="x" dataKey="date" tickFormatter={shortDate} tick={tick} tickLine={false} axisLine={{ stroke: '#3b3e43' }} minTickGap={36} />,
    <YAxis key="y" allowDecimals={false} tick={tick} tickLine={false} axisLine={false} width={52} />,
  ]
  return (
    <section className="panel flex min-w-0 flex-col p-5">
      <div className="mb-3 flex items-start justify-between gap-4">
        <div>
          <h2 className="font-semibold">{title}</h2>
          {note && <p className="text-soft text-sm">{note}</p>}
        </div>
        <button type="button" onClick={() => setTable(!table)} className="text-faint hover:text-ink shrink-0 text-sm">
          {table ? 'Show chart' : 'Show table'}
        </button>
      </div>
      {series.length > 1 && !table && (
        <ul className="text-soft mb-2 flex flex-wrap gap-x-4 text-[13px]">
          {series.map((s) => (
            <li key={s.key} className="flex items-center gap-1.5">
              <span className="size-2.5 rounded-sm" style={{ background: s.colour }} /> {s.label}
            </li>
          ))}
        </ul>
      )}
      {table ? (
        <div className="max-h-60 overflow-y-auto">
          <table className="w-full text-sm tabular-nums">
            <thead className="bg-panel text-faint sticky top-0 text-left">
              <tr>
                <th className="py-1 font-medium">Date</th>
                {series.map((s) => (
                  <th key={s.key} className="py-1 text-right font-medium">{s.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.toReversed().map((r) => (
                <tr key={r.date} className="border-line border-t">
                  <td className="py-1">{shortDate(r.date)}</td>
                  {series.map((s) => (
                    <td key={s.key} className="py-1 text-right">{number(Number(r[s.key]))}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            {kind === 'area' ? (
              <AreaChart {...common}>
                {axes}
                <Tooltip content={<Tip series={series} />} cursor={{ stroke: '#8b8c8a' }} />
                {series.map((s) => (
                  <Area key={s.key} dataKey={s.key} name={s.label} type="linear" stroke={s.colour} strokeWidth={2} fill={s.colour} fillOpacity={0.1} isAnimationActive={false} />
                ))}
              </AreaChart>
            ) : (
              <BarChart {...common}>
                {axes}
                <Tooltip content={<Tip series={series} />} cursor={{ fill: '#ffffff0a' }} />
                {series.map((s, i) => (
                  <Bar key={s.key} dataKey={s.key} name={s.label} stackId="a" fill={s.colour} maxBarSize={24} stroke="#17181a" strokeWidth={1} radius={i === series.length - 1 ? [4, 4, 0, 0] : 0} isAnimationActive={false} />
                ))}
              </BarChart>
            )}
          </ResponsiveContainer>
        </div>
      )}
    </section>
  )
}
