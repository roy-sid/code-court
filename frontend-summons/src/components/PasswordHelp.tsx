import { useState, type FormEvent } from 'react'
import { api } from '@/api/client'

const box = 'mt-1 w-full border-[3px] border-ink p-3'

export default function PasswordHelp() {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('reset'))
  const [verify] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('verify'))
  const [open, setOpen] = useState(Boolean(token))
  const [message, setMessage] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = String(new FormData(event.currentTarget).get('value'))
    try {
      if (token) await api.resetPassword(token, value)
      else await api.forgot(value)
      if (token) window.history.replaceState(null, '', window.location.pathname)
      setMessage(token ? 'Password changed. You can sign in now.' : 'If that account exists, a reset link has been sent.')
    } catch {
      setMessage(token ? 'This link is invalid or has expired.' : 'Could not send. Try again shortly.')
    }
  }

  if (verify)
    return (
      <p className="mx-auto max-w-md px-8">
        <button className="bg-ink p-3 font-bold text-paper" onClick={() => api.verifyEmail(verify).then(
          () => { window.history.replaceState(null, '', window.location.pathname); setMessage('Email verified. You can sign in.') },
          () => setMessage('This link is invalid or has expired.'))}>Verify my email</button>
        <span role="status" className="block">{message}</span>
      </p>
    )
  if (!open) return <p className="mx-auto max-w-md px-8"><button className="underline" onClick={() => setOpen(true)}>Forgot password?</button></p>
  return (
    <form onSubmit={submit} className="mx-auto max-w-md space-y-3 px-8 py-4">
      <label className="block font-bold">{token ? 'New password' : 'Your email'}
        <input name="value" required type={token ? 'password' : 'email'} minLength={token ? 8 : 3} className={box} />
      </label>
      <button type="submit" className="bg-ink p-3 font-bold text-paper">{token ? 'Change password' : 'Send reset link'}</button>
      {message && <p role="status">{message}</p>}
    </form>
  )
}
