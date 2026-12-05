import { Card } from './Card'

// One summary number in a small card, shared by the Overview and Reports pages.
// A string hint gets the muted style; any other node is drawn as given and
// brings its own top margin.
export function StatTile({ label, value, hint }) {
  return (
    <Card className="px-4 py-3.5 sm:px-5 sm:py-4">
      <p className="text-[11px] font-semibold tracking-[0.08em] text-ink-subtle uppercase">{label}</p>
      <p className="mt-2 text-2xl leading-8 font-semibold tracking-tight text-ink tabular-nums sm:text-[28px]">{value}</p>
      {typeof hint === 'string' ? <p className="mt-2 text-xs text-ink-muted tabular-nums">{hint}</p> : hint}
    </Card>
  )
}
