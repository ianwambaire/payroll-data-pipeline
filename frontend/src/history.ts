import type { PayrollRecord } from './api'

export type Change =
  | { type: 'edit'; before: PayrollRecord; after: PayrollRecord }
  | { type: 'delete'; before: PayrollRecord }

export type History = { past: Change[]; future: Change[] }
export const emptyHistory: History = { past: [], future: [] }

type Action = { type: 'save'; change: Change } | { type: 'undo' | 'redo' | 'reset' }

export function historyReducer(state: History, action: Action): History {
  switch (action.type) {
    case 'reset': return emptyHistory
    case 'save': return { past: [...state.past, action.change].slice(-5), future: [] }
    case 'undo': {
      const change = state.past.at(-1)
      if (!change) return state
      return { past: state.past.slice(0, -1), future: [...state.future, change] }
    }
    case 'redo': {
      const change = state.future.at(-1)
      if (!change) return state
      return { past: [...state.past, change], future: state.future.slice(0, -1) }
    }
  }
}
