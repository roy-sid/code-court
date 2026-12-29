import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { api, session } from '@/api/client'
import Button from '@/components/Button'
import PasswordHelp from '@/components/PasswordHelp'
import CaseFiles from '@/components/CaseFiles'
import CourtGuide from '@/components/CourtGuide'

export default function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<'loading' | 'open' | 'in' | 'out' | 'down'>('loading')
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [error, setError] = useState('')
  const [files, setFiles] = useState(false)

  useEffect(() => {
    api.authState().then(setState, () => setState('down'))
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    try {
      const reply = await api.signIn(mode, String(data.get('email')), String(data.get('password')))
      if (reply.verify) return setError('Check your email for the verification link, then sign in.')
      session.set('1') // a flag only: the token never reaches scripts
      setState('in')
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : 'Check your details. Passwords need 8 characters.')
    }
  }

  async function signOut() {
    await api.signOut().catch(() => undefined)
    session.set('')
    window.location.reload()
  }

  if (state === 'loading') return <p className="p-8 text-xl">Loading…</p>
  if (state === 'down') return <p className="p-8 text-xl">The server cannot be reached. Reload to try again.</p>
  if (state === 'out')
    return (
      <>
      <form onSubmit={submit} className="mx-auto max-w-md space-y-4 p-8">
        <h1 className="display text-6xl">{mode === 'login' ? 'Sign in' : 'Register'}</h1>
        <label className="block font-bold">Email
          <input name="email" type="email" required className="mt-1 w-full border-[3px] border-ink p-3" />
        </label>
        <label className="block font-bold">Password
          <input name="password" type="password" minLength={8} required className="mt-1 w-full border-[3px] border-ink p-3" />
        </label>
        {error && <p role="alert" className="font-bold text-ultra">{error}</p>}
        <button type="submit" className="w-full bg-ultra p-4 text-xl font-bold text-paper">Continue</button>
        <button type="button" className="underline" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError('') }}>
          {mode === 'login' ? 'Create an account' : 'I already have an account'}
        </button>
      </form>
      <PasswordHelp />
      </>
    )
  return (
    <>
      <CourtGuide />
      {files ? <CaseFiles onClose={() => setFiles(false)} /> : children}
      {state === 'in' && <div className="flex gap-3 p-5"><Button tone="blue" onClick={() => setFiles(true)}>Case files</Button><Button tone="outline" onClick={signOut}>Sign out</Button></div>}
    </>
  )
}
