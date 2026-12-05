import { CalendarRange, ChartColumn, Download, Settings2, TriangleAlert, Users } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { Button } from '../../components/Button'
import { Card, CardHeader } from '../../components/Card'
import { EmptyState } from '../../components/EmptyState'
import { PageHeader } from '../../components/PageHeader'
import { SelectField } from '../../components/SelectField'
import { StatTile } from '../../components/StatTile'
import { StatusBadge } from '../../components/StatusBadge'
import { TextField } from '../../components/TextField'
import { useAuth } from '../../context/auth'
import { useOrganization } from '../../context/organization'
import { useServices } from '../../context/services'
import { formatDate, formatWait } from '../../utils/format'

// The page opens on today and the 13 days before it.
const DEFAULT_DAYS = 14

// Columns of the two tables. Numbers are right-aligned so they line up.
const SERVICE_COLUMNS = [
  { label: 'Service' },
  { label: 'Status' },
  { label: 'Waiting now', numeric: true },
  { label: 'Visits', numeric: true },
  { label: 'Served', numeric: true },
  { label: 'Average wait', numeric: true },
]

const USER_COLUMNS = [
  { label: 'Name' },
  { label: 'Email' },
  { label: 'Last visit' },
  { label: 'Visits', numeric: true },
  { label: 'Served', numeric: true },
]

const dayFormat = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' })

export default function Reports() {
  const { currentUser } = useAuth()
  const { organization } = useOrganization()
  const { services } = useServices()

  // Worked out once, when the page opens. All dates are UTC days, like the server's.
  const [today] = useState(() => utcDay())
  const [from, setFrom] = useState(() => utcDay(DEFAULT_DAYS - 1))
  const [to, setTo] = useState(today)
  const [serviceChoice, setServiceChoice] = useState('all')
  // Bumped by "Try again" to ask for the same filters once more.
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState({ key: null, report: null, error: null })
  // The CSV being downloaded ('visits', 'services' or 'users'), or null.
  const [downloading, setDownloading] = useState(null)
  // Why the last download failed, or null.
  const [downloadError, setDownloadError] = useState(null)

  const organizationId = organization.id
  const people = organization.personPlural.toLowerCase()

  // A chosen service that has since gone from the list counts as "All services".
  // All is undefined, not '', so the client leaves it out of the URL. Being a
  // plain string, it also keeps the 5-second services poll from refetching the report.
  const serviceId = services.some((service) => service.id === serviceChoice) ? serviceChoice : undefined

  const dateErrors = checkRange(from, to, today)
  const invalid = Boolean(dateErrors.from || dateErrors.to)

  // Everything the report depends on. Loading is worked out by comparing it with
  // the key of the last answer, so the effect never has to set state up front.
  // The user is in it because the DevTools organization switch changes the
  // organization a moment before the new admin is signed in. The request in
  // between gets a 403, so the report asks again once they are.
  const key = [currentUser?.id, organizationId, from, to, serviceId ?? 'all', attempt].join('|')

  useEffect(() => {
    if (invalid) return

    let cancelled = false
    api
      .get(`/organizations/${organizationId}/reports`, { params: { from, to, serviceId } })
      .then((data) => {
        if (!cancelled) setResult({ key, report: readReport(data, { from, to }), error: null })
      })
      .catch((error) => {
        if (!cancelled) setResult({ key, report: null, error })
      })

    // The filters changed before the answer came back, so that answer is out of date.
    return () => {
      cancelled = true
    }
  }, [organizationId, from, to, serviceId, invalid, key])

  const current = result.key === key
  const loading = !invalid && !current
  const error = current ? result.error : null
  // While new filters load, or the dates are invalid, the last report stays on screen, dimmed.
  const { report } = result

  // A 422 from the server says which date it didn't accept.
  const fieldErrors = {
    from: dateErrors.from ?? error?.fields?.from,
    to: dateErrors.to ?? error?.fields?.to,
  }

  const serviceOptions = [
    { value: 'all', label: 'All services' },
    ...services.map((service) => ({ value: service.id, label: service.name })),
  ]

  async function downloadCsv(name) {
    setDownloading(name)
    setDownloadError(null)
    try {
      await api.download(`/organizations/${organizationId}/reports/${name}.csv`, {
        params: { from, to, serviceId },
        // Only used if the name the server gave the file can't be read.
        filename: `queuesmart-${name}${serviceId ? `-${serviceId}` : ''}-${from}-to-${to}.csv`,
      })
    } catch (cause) {
      setDownloadError(`Couldn’t download the ${name} CSV. ${describeError(cause)}`)
    } finally {
      setDownloading(null)
    }
  }

  // Each CSV gets the same filters as the report on screen, so the file matches
  // the tables. One download at a time keeps the busy state simple.
  function csvButton(name, label) {
    return (
      <Button variant="secondary" size="sm" disabled={invalid || downloading !== null} onClick={() => downloadCsv(name)}>
        <Download />
        {downloading === name ? 'Downloading…' : label}
      </Button>
    )
  }

  let body
  if (error) {
    body = (
      <Card>
        <div role="alert">
          <EmptyState
            icon={TriangleAlert}
            title="Couldn’t load the report"
            description={describeError(error)}
            action={
              <Button variant="secondary" size="sm" onClick={() => setAttempt((n) => n + 1)}>
                Try again
              </Button>
            }
          />
        </div>
      </Card>
    )
  } else if (!report) {
    body = (
      <Card>
        {invalid ? (
          <EmptyState icon={CalendarRange} title="Check the dates" description="Fix the dates above to see the report." />
        ) : (
          <EmptyState icon={ChartColumn} title="Loading the report" description="Fetching it from the server." />
        )}
      </Card>
    )
  } else {
    const { summary, range } = report
    const rangeLabel = range.from === range.to ? formatDay(range.from) : `${formatDay(range.from)} – ${formatDay(range.to)}`
    const share = (count) => (summary.visits ? `${Math.round((count / summary.visits) * 100)}% of visits` : 'No visits')

    body = (
      <div aria-busy={loading} className={`transition-opacity ${current ? '' : 'opacity-60'}`}>
        <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:gap-4 xl:grid-cols-6">
          <StatTile label="Visits" value={summary.visits} hint={rangeLabel} />
          <StatTile label="Served" value={summary.served} hint={share(summary.served)} />
          <StatTile label="Left queue" value={summary.left} hint={share(summary.left)} />
          <StatTile label="Removed" value={summary.removed} hint={share(summary.removed)} />
          <StatTile label="No-show" value={summary.noShow} hint={share(summary.noShow)} />
          <StatTile label="Average wait" value={waitText(summary.averageWait)} hint="Served visits only" />
        </div>

        <Card className="mb-6">
          <CardHeader
            title="Services"
            description="Waiting now is live. The other columns follow the filters."
            action={csvButton('services', <>Download CSV<span className="sr-only"> of services</span></>)}
          />
          {report.services.length === 0 ? (
            <EmptyState icon={Settings2} title="No services yet" description="Add a service and its visits will show up here." />
          ) : (
            <ReportTable caption={`Services, ${rangeLabel}`} columns={SERVICE_COLUMNS}>
              {report.services.map((service) => (
                <tr key={service.id} className="transition-colors hover:bg-sunken">
                  <th scope="row" className="px-5 py-3 text-left font-medium text-ink">{service.name}</th>
                  <td className="px-5 py-3">
                    <StatusBadge status={service.status} />
                  </td>
                  <CountCell count={service.waitingNow} />
                  <CountCell count={service.visits} />
                  <CountCell count={service.served} />
                  <td
                    className={`px-5 py-3 text-right whitespace-nowrap tabular-nums ${service.averageWait === null ? 'text-ink-subtle' : 'text-ink'}`}
                  >
                    {waitText(service.averageWait)}
                  </td>
                </tr>
              ))}
            </ReportTable>
          )}
        </Card>

        <Card>
          <CardHeader
            title={organization.personPlural}
            description="Everyone who joined a line in this range."
            action={csvButton('users', <>Download CSV<span className="sr-only"> of {people}</span></>)}
          />
          {report.users.length === 0 ? (
            <EmptyState icon={Users} title="No visits in this range" description="Try a longer date range or a different service." />
          ) : (
            <ReportTable caption={`${organization.personPlural}, ${rangeLabel}`} columns={USER_COLUMNS}>
              {report.users.map((user) => (
                <tr key={user.id} className="transition-colors hover:bg-sunken">
                  <th scope="row" className="px-5 py-3 text-left font-medium text-ink">{user.name}</th>
                  <td className="px-5 py-3 text-ink-muted">{user.email}</td>
                  <td className="px-5 py-3 whitespace-nowrap text-ink tabular-nums">
                    {user.lastVisitAt ? formatDate(user.lastVisitAt) : '—'}
                  </td>
                  <CountCell count={user.visits} />
                  <CountCell count={user.served} />
                </tr>
              ))}
            </ReportTable>
          )}
        </Card>
      </div>
    )
  }

  return (
    <>
      <PageHeader
        eyebrow="Administration"
        title="Reports"
        description="Visits, outcomes and waits for the dates and service you pick."
        actions={csvButton('visits', 'Download visits CSV')}
      />

      <Card className="mb-6 px-5 py-4">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,2fr)] lg:max-w-3xl">
          <TextField
            type="date"
            label="From"
            name="report-from"
            value={from}
            max={today}
            error={fieldErrors.from}
            onChange={(event) => setFrom(event.target.value)}
          />
          <TextField
            type="date"
            label="To"
            name="report-to"
            value={to}
            min={from}
            max={today}
            error={fieldErrors.to}
            onChange={(event) => setTo(event.target.value)}
          />
          <SelectField
            label="Service"
            name="report-service"
            options={serviceOptions}
            value={serviceId ?? 'all'}
            onChange={(event) => setServiceChoice(event.target.value)}
          />
        </div>
        <p className="mt-3 text-xs text-ink-muted">Days run midnight to midnight UTC, the way the server counts them.</p>
        {downloadError && (
          <p role="alert" className="mt-2 text-xs text-red-700">
            {downloadError}
          </p>
        )}
      </Card>

      {body}
    </>
  )
}

// A table that scrolls sideways on narrow screens. The scroll box can take focus
// so keyboard users can scroll it too; the caption names the table for screen readers.
function ReportTable({ caption, columns, children }) {
  return (
    <div role="region" aria-label={caption} tabIndex={0} className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="border-b border-line bg-sunken text-xs text-ink-muted">
          <tr>
            {columns.map((column) => (
              <th
                key={column.label}
                scope="col"
                className={`px-5 py-2.5 font-medium whitespace-nowrap ${column.numeric ? 'text-right' : ''}`}
              >
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  )
}

// A count, greyed out when it is zero so the busy rows stand out.
function CountCell({ count }) {
  return <td className={`px-5 py-3 text-right tabular-nums ${count ? 'text-ink' : 'text-ink-subtle'}`}>{count}</td>
}

// A UTC day as YYYY-MM-DD (what <input type="date"> uses), daysBack days before
// today. The report API counts whole UTC days, so the page does too. On a US
// evening that is already tomorrow's date, and it keeps tonight's visits in range.
function utcDay(daysBack = 0) {
  const date = new Date()
  date.setUTCDate(date.getUTCDate() - daysBack)
  return date.toISOString().slice(0, 10)
}

// "Nov 21" for a YYYY-MM-DD day. The T00:00 makes it local midnight; a bare
// date is read as UTC midnight, which is the day before in the US.
function formatDay(day) {
  return dayFormat.format(new Date(`${day}T00:00`))
}

// Messages for the date fields, or {} when the range is fine. YYYY-MM-DD strings
// sort like the dates they stand for, so comparing them as strings works.
function checkRange(from, to, today) {
  const errors = {}
  if (!from) errors.from = 'Enter a start date.'
  else if (from > today) errors.from = 'The start date can’t be in the future.'

  if (!to) errors.to = 'Enter an end date.'
  else if (to > today) errors.to = 'The end date can’t be in the future.'
  else if (!errors.from && from > to) errors.to = 'Pick an end date on or after the start date.'
  return errors
}

// Average waits are whole minutes, or null when no one was served (see readReport).
function waitText(minutes) {
  return minutes === null ? '—' : formatWait(Math.round(minutes))
}

// What to tell the admin when a report request fails. Until the report API is
// merged, the server doesn't know the path and answers with a bare "Not Found".
function describeError(error) {
  if (error.status === 404 && error.message === 'Not Found') return 'Reports aren’t available on this server yet.'
  return error.message || 'Something went wrong.'
}

// The report as this page uses it, plus the dates it covers. The names come from
// backend/app/models/report.py. Every key the API sends is read here and nowhere
// else, so a rename on the backend is a fix in one place.
function readReport(data, range) {
  const { summary } = data
  return {
    range,
    summary: {
      visits: summary.visits,
      served: summary.served,
      left: summary.left,
      removed: summary.removed,
      noShow: summary.noShow,
      averageWait: averageWait(summary),
    },
    services: data.services.map((service) => ({
      id: service.serviceId,
      name: service.name,
      status: service.isOpen ? 'open' : 'closed',
      waitingNow: service.waitingNow,
      visits: service.visits,
      served: service.served,
      averageWait: averageWait(service),
    })),
    users: data.users.map((user) => ({
      id: user.userId,
      name: user.name,
      email: user.email,
      lastVisitAt: asUtc(user.lastVisit),
      visits: user.visits,
      served: user.served,
    })),
  }
}

// The server sends an average wait of 0 when nobody was served. Null shows "—"
// instead of claiming "0 min".
function averageWait(row) {
  return row.served ? row.averageWait : null
}

// Times are stored in UTC but can come back with no offset, and the browser reads
// a time with no offset as local, which puts evening visits on the next day.
// Marks such a time as UTC, the way the backend's wait_time._utc does.
function asUtc(iso) {
  return iso && !/(Z|[+-]\d\d:?\d\d)$/i.test(iso) ? `${iso}Z` : iso
}
