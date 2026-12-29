import { useState } from 'react'
import Button from '@/components/Button'

const steps = ['Connect repository', 'Configure examination', 'Enter courtroom', 'Receive verdict', 'Study and return']
const KEY = 'cc-guide-seen'
const seen = () => { try { return localStorage.getItem(KEY) === '1' } catch { return false } }

export default function CourtGuide() {
  const [open, setOpen] = useState(() => !seen())
  const close = () => { try { localStorage.setItem(KEY, '1') } catch { /* storage blocked */ } setOpen(false) }
  if (!open) return <div className="px-5 py-2"><button className="underline" onClick={() => setOpen(true)}>Court Guide</button></div>
  return (
    <aside aria-label="Court Guide" className="border-b-[3px] border-ink bg-paper p-5">
      <h2 className="display text-4xl">The Court Guide</h2>
      <ol className="list-decimal pl-6 text-lg">{steps.map((step) => <li key={step}>{step}</li>)}</ol>
      <Button tone="outline" onClick={close}>Dismiss</Button>
    </aside>
  )
}
