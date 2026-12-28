import { useEffect, useRef, useState } from 'react'
import { api } from '@/api/client'
import type { Language } from '@/api/types'
import Button from '@/components/Button'
import { trialStore } from '@/trial/useTrial'
import { player } from './Spoken'

const MAX_SECONDS = 29 // Saaras REST accepts at most 30 seconds.
const TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']

type Phase = 'closed' | 'idle' | 'asking' | 'recording' | 'transcribing'

export default function Recorder({ language, hasTranscript, onBusy }: { language: Language; hasTranscript: boolean; onBusy: (busy: boolean) => void }) {
  const [phase, setPhase] = useState<Phase>('closed')
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState('')
  const canvas = useRef<HTMLCanvasElement>(null)
  const release = useRef<() => void>(() => {})
  const run = useRef(0) // bumped on cancel and unmount so late results are ignored

  useEffect(() => () => { run.current += 1; release.current(); onBusy(false) }, [])

  function change(next: Phase) {
    setPhase(next)
    onBusy(next === 'asking' || next === 'recording' || next === 'transcribing')
  }

  function fail(message: string) {
    release.current()
    setError(`${message} You can retry or type your answer instead.`)
    change('idle')
  }

  async function start() {
    const mine = ++run.current
    setError('')
    setSeconds(0)
    player.pause()
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return fail('This browser cannot record audio here.')
    change('asking')
    let stream: MediaStream | undefined
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (mine !== run.current) return stream.getTracks().forEach((t) => t.stop())

      const mimeType = TYPES.find((t) => MediaRecorder.isTypeSupported(t))
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
      const context = new AudioContext()
      const analyser = context.createAnalyser()
      context.createMediaStreamSource(stream).connect(analyser)
      const samples = new Uint8Array(analyser.fftSize)
      const levels: number[] = new Array(48).fill(0)
      const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      const started = Date.now()
      let frame = 0
      let drawn = 0

      const draw = (now: number) => {
        frame = requestAnimationFrame(draw)
        const elapsed = Math.floor((Date.now() - started) / 1000)
        setSeconds(elapsed)
        if (elapsed >= MAX_SECONDS && recorder.state === 'recording') recorder.stop()
        const el = canvas.current
        const g = el?.getContext('2d')
        if (!el || !g || now - drawn < (calm ? 300 : 50)) return
        drawn = now
        analyser.getByteTimeDomainData(samples)
        const rms = Math.sqrt(samples.reduce((sum, v) => sum + ((v - 128) / 128) ** 2, 0) / samples.length)
        levels.push(Math.min(1, rms * 4))
        levels.shift()
        g.clearRect(0, 0, el.width, el.height)
        g.fillStyle = '#1B1BD1'
        // Reduced motion: a single level meter instead of scrolling bars.
        if (calm) g.fillRect(0, 30, Math.max(4, levels[47]! * el.width), 40)
        else levels.forEach((level, i) => {
          const height = Math.max(3, level * el.height)
          g.fillRect(i * 10, (el.height - height) / 2, 7, height)
        })
      }

      let done = false
      release.current = () => {
        if (done) return
        done = true
        cancelAnimationFrame(frame)
        if (recorder.state !== 'inactive') recorder.stop()
        stream!.getTracks().forEach((t) => t.stop())
        void context.close()
      }

      const chunks: Blob[] = []
      recorder.ondataavailable = (e) => chunks.push(e.data)
      recorder.onerror = () => { run.current += 1; fail('Recording failed.') }
      recorder.onstop = async () => {
        release.current()
        if (mine !== run.current) return
        const audio = new Blob(chunks, { type: recorder.mimeType || chunks[0]?.type || mimeType })
        if (!audio.size) return fail('No audio was captured.')
        change('transcribing')
        try {
          const { transcript } = await api.transcribe(audio, language)
          if (mine !== run.current) return
          if (!transcript.trim()) return fail('The transcript was empty.')
          trialStore.setDraft(transcript)
          change('closed')
        } catch (cause) {
          if (mine === run.current) fail(cause instanceof Error && cause.message ? cause.message : 'Transcription failed.')
        }
      }
      recorder.start()
      change('recording')
      frame = requestAnimationFrame(draw)
    } catch (cause) {
      stream?.getTracks().forEach((t) => t.stop())
      if (mine !== run.current) return
      const name = (cause as DOMException).name
      fail(name === 'NotAllowedError' ? 'Microphone permission was denied.' : name === 'NotFoundError' ? 'No microphone was found.' : 'The microphone could not start.')
    }
  }

  function cancel() {
    run.current += 1
    release.current()
    change('closed')
  }

  if (phase === 'closed') {
    return (
      <Button tone="blue" className="w-full !py-6 !text-4xl" onClick={() => { setError(''); change('idle') }}>
        {hasTranscript ? 'Record again' : '● Open microphone'}
      </Button>
    )
  }

  return (
    <div className="space-y-4 border-[3px] border-ink bg-paper p-4">
      <p className="text-lg font-bold">Speak your answer clearly, in up to {MAX_SECONDS} seconds. You can check the text before it is submitted.</p>
      <p role="status" className="font-bold text-ultra">
        {{ idle: 'Ready to record', asking: 'Waiting for microphone permission', recording: 'Recording', transcribing: 'Transcribing your answer…' }[phase]}
      </p>
      {phase === 'recording' && (
        <>
          <canvas ref={canvas} width={480} height={100} className="h-24 w-full border-y-[3px] border-ink" aria-hidden="true" />
          <p className="font-mono text-2xl" data-testid="timer">0:{String(seconds).padStart(2, '0')} / 0:{MAX_SECONDS}</p>
        </>
      )}
      {error && <p role="alert" className="border-l-8 border-ink pl-3 font-bold">{error}</p>}
      <div className="flex flex-wrap gap-3">
        {phase === 'idle' && <Button tone="blue" onClick={() => void start()}>Start recording</Button>}
        {phase === 'recording' && <Button tone="ink" onClick={() => release.current()}>Stop recording</Button>}
        <Button tone="outline" onClick={cancel}>Cancel</Button>
      </div>
    </div>
  )
}
