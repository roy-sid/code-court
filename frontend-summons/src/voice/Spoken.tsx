import { useEffect, useRef, useState } from 'react'
import { api } from '@/api/client'
import type { Language } from '@/api/types'
import Button from '@/components/Button'

// One request per language and text, and one player for the whole app.
const cache = new Map<string, Promise<string>>()
export const player = new Audio()

function load(text: string, language: Language) {
  const key = `${language}\n${text}`
  let url = cache.get(key)
  if (!url) {
    url = api.synthesize(text, language).then((blob) => URL.createObjectURL(blob))
    cache.set(key, url)
    url.catch(() => cache.delete(key))
  }
  return url
}

type Status = 'loading' | 'speaking' | 'ready' | 'failed'

export default function Spoken({ text, language, label }: { text: string; language: Language; label: string }) {
  const [status, setStatus] = useState<Status>('loading')
  const run = useRef(0) // only the latest play() may act

  async function play() {
    const mine = ++run.current
    setStatus('loading')
    try {
      const url = await load(text, language)
      if (mine !== run.current) return
      player.src = url
      player.onended = player.onpause = () => setStatus('ready')
      player.onerror = () => setStatus('failed')
      // Autoplay can be blocked by the browser; the button then plays it.
      await player.play().then(() => setStatus('speaking'), () => setStatus('ready'))
    } catch {
      if (mine === run.current) setStatus('failed')
    }
  }

  useEffect(() => {
    void play()
    return () => {
      run.current += 1
      player.onended = player.onpause = player.onerror = null
      player.pause()
    }
  }, [])

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button tone="blue" disabled={status === 'loading'} onClick={() => void play()}>
        {status === 'failed' ? `Retry ${label} audio` : `Play ${label}`}
      </Button>
      <p role="status" className="font-bold">
        {{ loading: 'Preparing audio…', speaking: 'The judge is speaking', ready: '', failed: 'Audio failed. The written text is unaffected.' }[status]}
      </p>
    </div>
  )
}
