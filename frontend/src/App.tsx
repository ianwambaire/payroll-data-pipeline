import { use, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import {
  ArrowDownUp, ArrowLeft, ArrowRight, ArrowUpRight, CheckCircle2, ChevronDown,
  CircleAlert, ClipboardList, FileSpreadsheet, FolderOpen, LayoutList, LockKeyhole, Pencil, Plus, RefreshCw, Trash2,
  Redo2, Search, Undo2, Upload, Users, Wallet, X,
} from 'lucide-react'
import { fetchRecords, fetchTotals, uploadPayroll } from './api'
import type { ImportRun, PayrollRecord } from './api'
import { CommandPalette, useCommandPalette } from './CommandPalette'
import type { Command } from './CommandPalette'
import { Section } from './Section'
import { RecordForm } from './RecordForm'
import { usePayrollMutations } from './usePayrollMutations'

type Filter = 'all' | 'ready' | 'conflict'
const PAGE_SIZE = 12
const money = (value: string | number) => Number(value).toLocaleString('en-KE', {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
})
const periodLabel = (period: string) => new Date(period + '-01T00:00:00Z').toLocaleDateString('en-GB', {
  month: 'short', year: 'numeric', timeZone: 'UTC',
})
const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0].toUpperCase()).join('')

function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} className="modal" aria-labelledby="modal-title" onCancel={onClose} onClick={event => {
    if (event.target === event.currentTarget) onClose()
  }}>
    <div className="modal-header"><h2 id="modal-title">{title}</h2><button className="icon-button" aria-label="Close dialog" onClick={onClose}><X size={20} /></button></div>
    {children}
  </dialog>
}

function RecordDetails({ record, onClose, onEdit, onDelete, busy }: { record: PayrollRecord; onClose: () => void; onEdit: () => void; onDelete: () => void; busy: boolean }) {
  return <Modal title="Payroll record" onClose={onClose}>
    <div className="detail-person"><span className="avatar large">{initials(record.full_name)}</span><div><h3>{record.full_name}</h3><p>{record.kra_pin} · {record.department}</p></div></div>
    <div className="detail-summary"><span>Monthly PAYE · {periodLabel(record.period)}</span><strong>KES {money(record.paye)}</strong></div>
    <dl className="detail-grid">
      <dt>Employee ID</dt><dd>{record.employee_id}</dd><dt>Payment date</dt><dd>{record.payment_date || '—'}</dd>
      <dt>Gross salary</dt><dd>KES {money(record.gross_salary)}</dd>
      <dt>NSSF</dt><dd>KES {money(record.nssf)}</dd><dt>SHIF</dt><dd>KES {money(record.shif)}</dd>
      <dt>Housing levy</dt><dd>KES {money(record.housing_levy)}</dd><dt>Taxable pay</dt><dd>KES {money(record.taxable_pay)}</dd>
      <dt>Tax before relief</dt><dd>KES {money(record.tax_before_relief)}</dd>
      <dt>Source</dt><dd>Run {record.first_run_id}, line {record.first_line_number}</dd>
      <dt>Status</dt><dd><Status status={record.status} /></dd>
    </dl>
    {record.reserved ? <p className="locked-note"><LockKeyhole size={16} /> Reserved for gateway submission. Changes are locked.</p>
      : <div className="modal-actions"><button className="button danger-outline" onClick={onDelete} disabled={busy}><Trash2 size={16} /> Delete</button><button className="button primary" onClick={onEdit} disabled={busy}><Pencil size={16} /> Edit record</button></div>}
  </Modal>
}

function Status({ status }: { status: PayrollRecord['status'] }) {
  return <span className={`status ${status}`}><span className="status-dot" />{status === 'ready' ? 'Ready' : 'Needs review'}</span>
}

function Metrics({ request, chooseFilter }: {
  request: ReturnType<typeof fetchTotals>; chooseFilter: (filter: Filter) => void
}) {
  const totals = use(request)
  return (
        <section className="metrics" aria-label="Payroll totals">
          <div className="metric metric-feature"><span className="metric-label"><Wallet size={18} /> Total PAYE</span><strong>{<><small>KES</small> {money(totals.paye)}</>}</strong><span>Ready payroll records</span></div>
          <div className="metric"><span className="metric-label"><ClipboardList size={18} /> Payroll records</span><strong>{totals.records.toLocaleString()}</strong><span>Across all pay periods</span></div>
          <div className="metric"><span className="metric-label"><Users size={18} /> Employees</span><strong>{totals.employees.toLocaleString()}</strong><span>Unique taxpayer PINs</span></div>
          <button className="metric review-metric" onClick={() => chooseFilter('conflict')}><span className="metric-label"><CircleAlert size={18} /> Needs review <ArrowUpRight size={16} className="metric-arrow" /></span><strong>{totals.review.toLocaleString()}</strong><span>Flagged salary records</span></button>
        </section>
  )
}

function Records({ request, children }: { request: ReturnType<typeof fetchRecords>; children: ReactNode }) {
  use(request)
  return children
}

function App({ initialRecords, initialTotals }: {
  initialRecords: ReturnType<typeof fetchRecords>; initialTotals: ReturnType<typeof fetchTotals>
}) {
  const [records, setRecords] = useState<PayrollRecord[]>([])
  const [totalsRequest, setTotalsRequest] = useState(initialTotals)
  const [recordsRequest, setRecordsRequest] = useState(initialRecords)
  const [loading, setLoading] = useState(true)
  function refreshTotals() { setTotalsRequest(fetchTotals()) }
  const { visibleRecords, mutate, pending, message, dismissMessage, undo, redo, canUndo, canRedo, resetHistory } = usePayrollMutations(records, setRecords, refreshTotals)
  const [form, setForm] = useState<{ record?: PayrollRecord } | null>(null)
  const [deleting, setDeleting] = useState<PayrollRecord | null>(null)
  const [query, setQuery] = useState('')
  const deferredQuery = useDeferredValue(query)
  const [filter, setFilter] = useState<Filter>('all')
  const [period, setPeriod] = useState('all')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<PayrollRecord | null>(null)
  const [importing, setImporting] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState('')
  const [run, setRun] = useState<ImportRun | null>(null)
  const [descending, setDescending] = useState(false)

  function refreshRecords() {
    resetHistory()
    setLoading(true)
    setRecordsRequest(fetchRecords())
  }

  function refresh() {
    refreshRecords()
    refreshTotals()
  }

  useEffect(() => {
    let active = true
    recordsRequest.then(data => {
      if (active) {
        setRecords(data)
        setLoading(false)
      }
    }, () => {
      if (active) setLoading(false)
    })
    return () => { active = false }
  }, [recordsRequest])

  const periods = useMemo(() => Array.from(new Set(visibleRecords.map(record => record.period))).sort().reverse(), [visibleRecords])
  const filtered = useMemo(() => {
    const term = deferredQuery.trim().toLowerCase()
    const result = visibleRecords.filter(record => (filter === 'all' || record.status === filter)
      && (period === 'all' || record.period === period)
      && [record.full_name, record.kra_pin, record.employee_id, record.department].some(value => value.toLowerCase().includes(term)))
    return descending ? result.reverse() : result
  }, [visibleRecords, deferredQuery, filter, period, descending])
  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const visible = filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE)

  const busy = loading || uploading || pending
  const palette = useCommandPalette(!!(selected || form || deleting || importing))
  const commands: Command[] = [
    { label: 'Show all records', keywords: 'clear filters', run: () => {
      setQuery(''); setPeriod('all'); chooseFilter('all')
    } },
    { label: 'Show records needing review', keywords: 'conflicts', run: () => chooseFilter('conflict') },
    { label: 'Show ready records', run: () => chooseFilter('ready') },
  ]
  if (!busy && canUndo) commands.push({ label: 'Undo last change', run: undo })
  if (!busy && canRedo) commands.push({ label: 'Redo last change', run: redo })
  if (!busy) commands.unshift(
    { label: 'Add record', keywords: 'create new payroll', run: () => setForm({}) },
    { label: 'Import CSV', keywords: 'upload payroll', run: () => { setImporting(true); setUploadError('') } },
    { label: 'Refresh records', keywords: 'reload', run: refresh },
  )

  function chooseFilter(value: Filter) { setFilter(value); setPage(1) }

  async function submitImport() {
    if (!file) return
    setUploading(true)
    setUploadError('')
    try {
      const result = await uploadPayroll(file)
      setRun(result)
      setImporting(false)
      setFile(null)
      refresh()
    } catch (cause) {
      setUploadError(cause instanceof Error ? cause.message : 'Upload failed')
    } finally { setUploading(false) }
  }

  return <div className="workspace">
    <aside className="sidebar">
      <a className="brand" href="/" aria-label="Payroll workspace"><span className="brand-icon"><Wallet size={23} strokeWidth={2.2} /></span><span>payroll<span className="brand-period">.</span><small>WORKSPACE</small></span></a>
      <div className="side-label">Workspace</div>
      <nav aria-label="Workspace">
        <button className={`side-link ${filter !== 'conflict' ? 'active' : ''}`} onClick={() => { chooseFilter('all'); setPeriod('all'); setQuery('') }}><LayoutList size={19} /> Payroll records</button>
        <button className={`side-link ${filter === 'conflict' ? 'active' : ''}`} onClick={() => chooseFilter('conflict')}><CircleAlert size={18} /> Needs review</button>
        <button className="side-link" aria-label="Import payroll" disabled={busy} onClick={() => { setImporting(true); setUploadError('') }}><Upload size={18} /> Import payroll</button>
      </nav>
      <div className="sidebar-footer"><small>Payroll management · 2026</small></div>
    </aside>
    <main className="main">
      <header className="topbar"><span className="breadcrumb">Workspace <span>/</span> <strong>Payroll records</strong></span><div className="top-actions">
        <button className="icon-button" aria-label="Undo last change" title="Undo last change" disabled={busy || !canUndo} onClick={undo}><Undo2 size={18} /></button>
        <button className="icon-button" aria-label="Redo last change" title="Redo last change" disabled={busy || !canRedo} onClick={redo}><Redo2 size={18} /></button><button className="command-trigger" aria-label="Open command palette" aria-keyshortcuts="Meta+k Control+k" onClick={palette.show}><Search size={16} /><span>Commands</span><kbd>{/Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'}</kbd></button><button className="icon-button refresh-button" aria-label="Refresh records" onClick={() => void refresh()} disabled={busy}><RefreshCw size={19} /></button></div></header>
      <div className="content">
        {import.meta.env.VITE_PUBLIC_DEMO === 'true' && (
          <p>Public demo · Use fictional data only. Changes are shared and reset on restart.</p>
        )}
        <section className="page-heading"><div><div className="heading-kicker">PAYE · 2026</div><h1>Payroll records</h1><p>Review monthly payroll, PAYE calculations and records that need attention.</p></div><div className="heading-actions"><button className="button secondary" disabled={busy} onClick={() => { setImporting(true); setUploadError('') }}><Upload size={17} /> Import CSV</button><button className="button primary" disabled={busy} onClick={() => setForm({})}><Plus size={19} /> Add record</button></div></section>
        {message && <div className={`notice ${message.error ? 'notice-error' : ''}`} role={message.error ? 'alert' : 'status'}>{message.error ? <CircleAlert size={20} /> : <CheckCircle2 size={20} />}<div><strong>{message.text}</strong></div><button className="icon-button" aria-label="Dismiss message" onClick={dismissMessage}><X size={18} /></button></div>}
        {pending && <p className="mutation-status" role="status">Saving change…</p>}
        {run && <div className="notice" role="status"><CheckCircle2 size={20} /><div><strong>{run.filename} imported</strong><p>{run.loaded} loaded · {run.already_present} already present · {run.rejected} rejected · {run.duplicates_dropped} duplicates · {run.conflicts} conflicts</p></div><button className="icon-button" aria-label="Dismiss import result" onClick={() => setRun(null)}><X size={18} /></button></div>}
        <Section request={totalsRequest} name="totals" retry={refreshTotals}>
          <Metrics request={totalsRequest} chooseFilter={chooseFilter} />
        </Section>
        <Section request={recordsRequest} name="records" retry={refreshRecords}>
          <Records request={recordsRequest}>
        <section className="records-panel" aria-labelledby="records-heading">
          <div className="panel-heading"><div><h2 id="records-heading">All payroll records</h2><p>Browse saved employee returns by pay period.</p></div><span className="record-count">{visibleRecords.length} records</span></div>
          <div className="toolbar"><div className="tabs" aria-label="Filter status">
            {([['all', 'All records'], ['ready', 'Ready'], ['conflict', 'Needs review']] as const).map(([value, label]) =>
              <button key={value} className={filter === value ? 'selected' : ''} aria-pressed={filter === value} onClick={() => chooseFilter(value)}>{label}</button>
            )}
          </div><div className="filters"><label className="search"><Search size={17} /><input aria-label="Search payroll records" placeholder="Search name or PIN" value={query} onChange={event => { setQuery(event.target.value); setPage(1) }} />{query && <button className="icon-button" aria-label="Clear search" onClick={() => setQuery('')}><X size={15} /></button>}</label>
          <label className="period-filter"><select aria-label="Pay period" value={period} onChange={event => { setPeriod(event.target.value); setPage(1) }}><option value="all">All periods</option>{periods.map(value => <option key={value} value={value}>{periodLabel(value)}</option>)}</select><ChevronDown size={15} /></label></div></div>
          {visible.length === 0 ? <div className="empty-state"><FolderOpen size={34} /><h3>{records.length ? 'No matching records' : 'No payroll records yet'}</h3><p>{records.length ? 'Try a different search or pay period.' : 'Import a payroll CSV to start reviewing monthly returns.'}</p><button className="button secondary" onClick={() => records.length ? (setQuery(''), setPeriod('all'), chooseFilter('all')) : setImporting(true)}>{records.length ? 'Clear filters' : 'Import payroll'}</button></div>
          : <div className="table-wrap" aria-busy={query !== deferredQuery}>
            <table><thead><tr><th><button className="sort-button" onClick={() => setDescending(value => !value)}>Employee <ArrowDownUp size={13} /></button></th><th>Pay period</th><th className="number">Gross salary</th><th className="number">PAYE</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>{visible.map(record => <tr key={record.id}><td><div className="employee"><span className="avatar">{initials(record.full_name)}</span><div><strong>{record.full_name}</strong><small>{record.kra_pin} · {record.department || 'Unassigned'}</small></div></div></td><td data-label="Pay period">{periodLabel(record.period)}</td><td data-label="Gross salary" className="number">{money(record.gross_salary)}</td><td data-label="PAYE" className="number paye">{record.pending ? 'Calculating…' : money(record.paye)}</td><td>{record.pending ? <span className="status pending-status">Saving…</span> : record.reserved ? <span className="status reserved-status"><LockKeyhole size={12} /> Reserved</span> : <Status status={record.status} />}</td><td><button className="icon-button row-action" aria-label={`View ${record.full_name}, ${record.period}`} disabled={busy || record.pending} onClick={() => setSelected(record)}><ArrowRight size={18} /></button></td></tr>)}</tbody></table>
          </div>}
          {!loading && filtered.length > 0 && <footer className="table-footer"><span>Showing {(currentPage - 1) * PAGE_SIZE + 1}–{Math.min(currentPage * PAGE_SIZE, filtered.length)} of {filtered.length} records</span><div className="pagination"><button aria-label="Previous page" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}><ArrowLeft size={17} /></button><span>{currentPage} / {totalPages}</span><button aria-label="Next page" disabled={currentPage >= totalPages} onClick={() => setPage(currentPage + 1)}><ArrowRight size={17} /></button></div></footer>}
        </section>
          </Records>
        </Section>
        <footer className="footer">Amounts in Kenyan shillings (KES) <span>•</span> Assessment payroll rules</footer>
      </div>
    </main>
    {palette.open && <CommandPalette commands={commands} close={palette.close} />}
    {selected && <RecordDetails record={selected} busy={busy} onClose={() => setSelected(null)} onEdit={() => { setForm({ record: selected }); setSelected(null) }} onDelete={() => { setDeleting(selected); setSelected(null) }} />}
    {form && <Modal title={form.record ? 'Edit payroll record' : 'Add payroll record'} onClose={() => setForm(null)}>
      <RecordForm record={form.record} onCancel={() => setForm(null)} onSave={data => {
        if (form.record) mutate({ type: 'edit', record: form.record, data })
        else { setQuery(''); setPeriod('all'); chooseFilter('all'); setDescending(false); mutate({ type: 'create', data }) }
        setForm(null)
      }} />
    </Modal>}
    {deleting && <Modal title="Delete payroll record?" onClose={() => setDeleting(null)}>
      <p className="modal-intro">Remove the {periodLabel(deleting.period)} payroll record for <strong>{deleting.full_name}</strong> from the active list? The original import history will be retained.</p>
      <div className="modal-actions"><button className="button secondary" onClick={() => setDeleting(null)}>Cancel</button><button className="button danger" onClick={() => { mutate({ type: 'delete', record: deleting }); setDeleting(null) }}><Trash2 size={16} /> Delete record</button></div>
    </Modal>}
    {importing && <Modal title="Import payroll" onClose={() => { if (!uploading) setImporting(false) }}>
      <p className="modal-intro">Select a UTF-8 payroll CSV. The API will validate the rows and calculate PAYE.</p>
      <label className="file-field"><FileSpreadsheet size={27} /><strong>{file?.name || 'Choose CSV file'}</strong><span>CSV · up to 5 MB</span><input type="file" accept=".csv,text/csv" onChange={event => setFile(event.target.files?.[0] ?? null)} disabled={uploading} /></label>
      {uploadError && <p role="alert" className="error-text">{uploadError}</p>}
      <div className="modal-actions"><button className="button secondary" disabled={uploading} onClick={() => setImporting(false)}>Cancel</button><button className="button primary" disabled={!file || uploading} onClick={() => void submitImport()}><Upload size={17} />{uploading ? 'Importing…' : 'Import file'}</button></div>
    </Modal>}
  </div>
}
export default App
