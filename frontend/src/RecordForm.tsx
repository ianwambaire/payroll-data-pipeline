import { useState } from 'react'
import type { FormEvent } from 'react'
import type { PayrollInput, PayrollRecord } from './api'

const blank: PayrollInput = {
  employee_id: '', full_name: '', kra_pin: '', department: '', period: '2026-12', payment_date: '2026-12-31', gross_salary: '',
}

export function RecordForm({ record, onSave, onCancel }: {
  record?: PayrollRecord; onSave: (data: PayrollInput) => void; onCancel: () => void
}) {
  const [fields, setFields] = useState<PayrollInput>(() => record ? {
    employee_id: record.employee_id, full_name: record.full_name, kra_pin: record.kra_pin,
    department: record.department, period: record.period, payment_date: record.payment_date, gross_salary: record.gross_salary,
  } : blank)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSave(Object.fromEntries(Object.entries(fields).map(([key, value]) => [key, value.trim()])) as PayrollInput)
  }

  return <form onSubmit={submit}>
    <p className="modal-intro">{record ? 'Update employee details or salary. PAYE will be recalculated by the server.' : 'Enter employee and monthly salary details. The server calculates all deductions and PAYE.'}</p>
    <div className="form-grid">
      <label className="form-field wide">Full name<input required maxLength={200} autoFocus value={fields.full_name} onChange={e => setFields({ ...fields, full_name: e.target.value })} /></label>
      <label className="form-field">Employee ID<input required maxLength={100} value={fields.employee_id} onChange={e => setFields({ ...fields, employee_id: e.target.value })} /></label>
      <label className="form-field">Department<input required maxLength={100} value={fields.department} onChange={e => setFields({ ...fields, department: e.target.value })} /></label>
      <label className="form-field">KRA PIN<input required readOnly={!!record} maxLength={11} pattern="[APap][0-9]{9}[A-Za-z]" placeholder="A123456789B" value={fields.kra_pin} onChange={e => setFields({ ...fields, kra_pin: e.target.value.toUpperCase() })} /></label>
      <label className="form-field">Pay period<input type="month" required readOnly={!!record} min="2026-01" max="2026-12" value={fields.period} onChange={e => setFields({ ...fields, period: e.target.value })} /></label>
      <label className="form-field">Gross salary (KES)<input required inputMode="decimal" pattern="[0-9]+(\\.[0-9]+)?" maxLength={32} placeholder="30000.00" value={fields.gross_salary} onChange={e => setFields({ ...fields, gross_salary: e.target.value })} /></label>
      <label className="form-field">Payment date<input type="date" required value={fields.payment_date} onChange={e => setFields({ ...fields, payment_date: e.target.value })} /></label>
    </div>
    {record && <p className="form-hint">PIN and pay period are fixed because they identify this payroll record.</p>}
    <div className="modal-actions"><button type="button" className="button secondary" onClick={onCancel}>Cancel</button><button type="submit" className="button primary">{record ? 'Save changes' : 'Create record'}</button></div>
  </form>
}
