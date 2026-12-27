import { useEffect, useRef } from 'react'
import Masthead from '@/components/Masthead'
import Courtroom from '@/screens/Courtroom'
import Landing from '@/screens/Landing'
import Verdict from '@/screens/Verdict'
import { useTrial } from '@/trial/useTrial'

export default function App() {
  const { screen, question } = useTrial()
  // A new screen or question: go to the top and move focus to its heading.
  const view = `${screen}:${question?.question_id ?? ''}`
  const shown = useRef(view)

  useEffect(() => {
    if (shown.current === view) return
    shown.current = view
    window.scrollTo(0, 0)
    document.querySelector<HTMLElement>('main h1')?.focus({ preventScroll: true })
  }, [view])

  return (
    <div className="min-h-screen">
      <Masthead />
      <main key={screen} className="screen">
        {screen === 'landing' && <Landing />}
        {screen === 'courtroom' && <Courtroom />}
        {screen === 'verdict' && <Verdict />}
      </main>
    </div>
  )
}
