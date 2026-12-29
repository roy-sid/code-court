import { useEffect, useRef, useState } from 'react'
import Button from '@/components/Button'

const steps = ['Connect repository', 'Configure examination', 'Enter courtroom', 'Receive verdict', 'Study and return']
const KEY = 'cc-guide-seen'
const seen = () => { try { return localStorage.getItem(KEY) === '1' } catch { return false } }

export default function CourtGuide() {
  const [open, setOpen] = useState(() => !seen())
  const close = () => { try { localStorage.setItem(KEY, '1') } catch { /* storage blocked */ } setOpen(false) }
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { const d = dialog.current; if (open && d && !d.open) d.showModal?.() }, [open])
  return (
    <>
      <button type="button" className="min-h-11 underline underline-offset-4" onClick={() => setOpen(true)}>Court Guide</button>
      {open && (
        <dialog ref={dialog} onClose={close} aria-labelledby="guide-title" className="w-[min(32rem,92vw)] border-[3px] border-ink bg-paper p-6 text-left font-normal text-ink backdrop:bg-ink/70">
          <h2 id="guide-title" className="display text-4xl">The Court Guide</h2>
          <ol className="my-4 list-decimal space-y-1 pl-6 text-lg">{steps.map((step) => <li key={step}>{step}</li>)}</ol>
          <Button tone="outline" onClick={close}>Close</Button>
        </dialog>
      )}
    </>
  )
}
