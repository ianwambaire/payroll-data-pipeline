import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowRight, Search } from 'lucide-react'

export type Command = {
  label: string
  keywords?: string
  run: () => void
}

export function useCommandPalette(blocked: boolean) {
  const [open, setOpen] = useState(false)

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (blocked || event.isComposing || event.altKey || event.shiftKey ||
          !(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k') return
      event.preventDefault()
      if (!event.repeat) setOpen(value => !value)
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [blocked])

  return { open, show: () => setOpen(true), close: () => setOpen(false) }
}

export function CommandPalette({ commands, close }: { commands: Command[]; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const matches = commands.filter(command =>
    (command.label + ' ' + (command.keywords ?? '')).toLowerCase().includes(query.trim().toLowerCase()))
  const active = Math.min(index, matches.length - 1)

  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])

  useEffect(() => {
    if (active >= 0) document.getElementById('command-' + active)?.scrollIntoView({ block: 'nearest' })
  }, [active, query])

  function execute(command: Command) {
    dialog.current?.close()
    close()
    command.run()
  }

  return createPortal(
    <dialog className="modal palette" ref={dialog} aria-label="Command palette" onCancel={close}
      onClick={event => { if (event.target === event.currentTarget) close() }}>
      <div className="palette-search">
        <Search size={19} />
        <input autoFocus role="combobox" aria-label="Search commands" aria-expanded="true"
          aria-controls="commands" aria-autocomplete="list"
          aria-activedescendant={active >= 0 ? 'command-' + active : undefined}
          placeholder="Search commands" value={query}
          onChange={event => { setQuery(event.target.value); setIndex(0) }}
          onKeyDown={event => {
            if (event.nativeEvent.isComposing || !matches.length) return
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
              event.preventDefault()
              const step = event.key === 'ArrowDown' ? 1 : -1
              setIndex((active + step + matches.length) % matches.length)
            } else if (event.key === 'Enter') {
              event.preventDefault()
              execute(matches[active])
            }
          }} />
        <button className="palette-close" onClick={close} aria-label="Close commands">Esc</button>
      </div>
      <div id="commands" role="listbox" aria-label="Available commands">
        {matches.map((command, i) => <div key={command.label} id={'command-' + i}
          role="option" aria-selected={active === i} onMouseEnter={() => setIndex(i)}
          onClick={() => execute(command)}>{command.label}<ArrowRight size={16} /></div>)}
      </div>
      {!matches.length && <p role="status" className="palette-empty">No matching commands</p>}
      <div className="palette-help">↑ ↓ Navigate <span>Enter to run</span></div>
    </dialog>, document.body,
  )
}
