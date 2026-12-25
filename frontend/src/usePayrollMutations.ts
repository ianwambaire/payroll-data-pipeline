import { startTransition, useOptimistic, useReducer, useRef, useState, useTransition } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { createRecord, updateRecord, deleteRecord, restoreRecord } from './api'
import type { PayrollInput, PayrollRecord } from './api'

import { emptyHistory, historyReducer } from './history'

export type VisibleRecord = PayrollRecord & { pending?: boolean }
export type Mutation = { type: 'create'; data: PayrollInput }
  | { type: 'edit'; record: PayrollRecord; data: PayrollInput }
  | { type: 'delete'; record: PayrollRecord }
  | { type: 'restore'; record: PayrollRecord }

function preview(records: VisibleRecord[], action: Mutation): VisibleRecord[] {
  if (action.type === 'restore') return [{ ...action.record, pending: true }, ...records]
  if (action.type === 'delete') return records.filter(record => record.id !== action.record.id)
  if (action.type === 'edit') return records.map(record => record.id === action.record.id
    ? { ...record, ...action.data, pending: true } : record)
  return [{ ...action.data, id: -1, nssf: '0', shif: '0', housing_levy: '0', taxable_pay: '0',
    tax_before_relief: '0', paye: '0', status: 'ready', reserved: false,
    first_run_id: 0, first_line_number: 0, pending: true }, ...records]
}

export function usePayrollMutations(records: PayrollRecord[], setRecords: Dispatch<SetStateAction<PayrollRecord[]>>, onSaved: () => void) {
  const [visibleRecords, applyOptimistic] = useOptimistic<VisibleRecord[], Mutation>(records, preview)
  const [history, dispatch] = useReducer(historyReducer, emptyHistory)
  const [pending, begin] = useTransition()
  const busy = useRef(false)
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null)

  function mutate(action: Mutation, direction?: 'undo' | 'redo') {
    if (busy.current) return
    busy.current = true
    setMessage(null)
    begin(async () => {
      applyOptimistic(action)
      try {
        let saved: PayrollRecord | undefined
        if (action.type === 'delete') await deleteRecord(action.record.id)
        else if (action.type === 'restore') saved = await restoreRecord(action.record.id)
        else if (action.type === 'edit') saved = await updateRecord(action.record.id, action.data)
        else saved = await createRecord(action.data)

        startTransition(() => {
          if (action.type === 'delete') {
            setRecords(current => current.filter(record => record.id !== action.record.id))
          } else if (saved) {
            const confirmed = saved
            setRecords(current => action.type === 'edit'
              ? current.map(record => record.id === confirmed.id ? confirmed : record)
              : [confirmed, ...current])
          }
          if (direction) dispatch({ type: direction })
          else if (action.type === 'edit' && saved) {
            dispatch({ type: 'save', change: { type: 'edit', before: action.record, after: saved } })
          } else if (action.type === 'delete') {
            dispatch({ type: 'save', change: { type: 'delete', before: action.record } })
          }
        })
        onSaved()
        const text = direction === 'undo' ? 'Change undone.' : direction === 'redo' ? 'Change redone.'
          : action.type === 'create' ? 'Payroll record created.' : action.type === 'edit'
            ? 'Payroll record updated.' : 'Payroll record deleted.'
        setMessage({ text, error: false })
      } catch (error) {
        // Leaving the confirmed state untouched makes useOptimistic discard its preview.
        const reason = error instanceof Error ? error.message : 'Request failed'
        setMessage({ text: `${reason} Your changes were rolled back.`, error: true })
      } finally { busy.current = false }
    })
  }

  function replay(direction: 'undo' | 'redo') {
    const change = (direction === 'undo' ? history.past : history.future).at(-1)
    if (!change) return
    if (change.type === 'delete') {
      mutate({ type: direction === 'undo' ? 'restore' : 'delete', record: change.before }, direction)
    } else {
      const target = direction === 'undo' ? change.before : change.after
      const { employee_id, full_name, kra_pin, period, gross_salary, department, payment_date } = target
      mutate({ type: 'edit', record: target, data: {
        employee_id, full_name, kra_pin, period, gross_salary, department, payment_date,
      } }, direction)
    }
  }

  return {
    visibleRecords, mutate, pending, message, dismissMessage: () => setMessage(null),
    undo: () => replay('undo'), redo: () => replay('redo'),
    canUndo: history.past.length > 0, canRedo: history.future.length > 0,
    resetHistory: () => dispatch({ type: 'reset' }),
  }
}
