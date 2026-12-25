export type PayrollRecord = {
  id: number
  employee_id: string
  full_name: string
  kra_pin: string
  department: string
  period: string
  payment_date: string
  gross_salary: string
  nssf: string
  shif: string
  housing_levy: string
  taxable_pay: string
  tax_before_relief: string
  paye: string
  status: 'ready' | 'conflict'
  first_run_id: number
  first_line_number: number
  reserved: boolean
}

export type PayrollInput = Pick<PayrollRecord, 'employee_id' | 'full_name' | 'kra_pin' | 'department' | 'period' | 'payment_date' | 'gross_salary'>

export type ImportRun = {
  id: number
  filename: string
  rows_read: number
  loaded: number
  already_present: number
  rejected: number
  duplicates_dropped: number
  conflicts: number
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, options)
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(typeof data?.detail === 'string' ? data.detail : `Request failed (${response.status})`)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

export const fetchRecords = () => request<PayrollRecord[]>('/payroll-records')

const jsonBody = (data: PayrollInput) => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) })

export const createRecord = (data: PayrollInput) => request<PayrollRecord>('/payroll-records', { method: 'POST', ...jsonBody(data) })
export const updateRecord = (id: number, data: PayrollInput) => request<PayrollRecord>(`/payroll-records/${id}`, { method: 'PUT', ...jsonBody(data) })
export const deleteRecord = (id: number) => request<void>(`/payroll-records/${id}`, { method: 'DELETE' })
export const restoreRecord = (id: number) => request<PayrollRecord>(`/payroll-records/${id}/restore`, { method: 'POST' })
export const fetchRecord = (id: number) => request<PayrollRecord>(`/payroll-records/${id}`)

export function uploadPayroll(file: File) {
  const data = new FormData()
  data.append('file', file)
  return request<ImportRun>('/runs', { method: 'POST', body: data })
}

export type Totals = { employees: number; paye: string; review: number; records: number }
export const fetchTotals = () => request<Totals>('/payroll-totals')
