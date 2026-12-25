import { startTransition, useOptimistic, useRef, useState, useTransition } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { createRecord, updateRecord, deleteRecord } from './api'
import type { PayrollInput, PayrollRecord } from './api'

export type VisibleRecord = PayrollRecord & { pending?: boolean }
export type Mutation = { type: 'create'; data: PayrollInput }
  | { type: 'edit'; record: PayrollRecord; data: PayrollInput }
  | { type: 'delete'; record: PayrollRecord }

function preview(records: VisibleRecord[], action: Mutation): VisibleRecord[] {
  if (action.type === 'delete') return records.filter(record => record.id !== action.record.id)
  if (action.type === 'edit') return records.map(record => record.id === action.record.id
    ? { ...record, ...action.data, pending: true } : record)
  return [{ ...action.data, id: -1, nssf: '0', shif: '0', housing_levy: '0', taxable_pay: '0',
    tax_before_relief: '0', paye: '0', status: 'ready', reserved: false,
    first_run_id: 0, first_line_number: 0, pending: true }, ...records]
}

export function usePayrollMutations(records: PayrollRecord[], setRecords: Dispatch<SetStateAction<PayrollRecord[]>>, onSaved: () => void) {
  const [visibleRecords, applyOptimistic] = useOptimistic<VisibleRecord[], Mutation>(records, preview)
  const [pending, begin] = useTransition()
  const busy = useRef(false)
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null)

  function mutate(action: Mutation) {
    if (busy.current) return
    busy.current = true
    setMessage(null)
    begin(async () => {
      applyOptimistic(action)
      try {
        if (action.type === 'delete') {
          await deleteRecord(action.record.id)
          startTransition(() => setRecords(current => current.filter(record => record.id !== action.record.id)))
        } else {
          const saved = action.type === 'create' ? await createRecord(action.data) : await updateRecord(action.record.id, action.data)
          startTransition(() => setRecords(current => action.type === 'create' ? [saved, ...current]
            : current.map(record => record.id === saved.id ? saved : record)))
        }
        onSaved()
        setMessage({ text: action.type === 'create' ? 'Payroll record created.' : action.type === 'edit' ? 'Payroll record updated.' : 'Payroll record deleted.', error: false })
      } catch (error) {
        // Leaving the confirmed state untouched makes useOptimistic discard its preview.
        const reason = error instanceof Error ? error.message : 'Request failed'
        setMessage({ text: `${reason} Your changes were rolled back.`, error: true })
      } finally { busy.current = false }
    })
  }

  return { visibleRecords, mutate, pending, message, dismissMessage: () => setMessage(null) }
}
