import { FormEvent, useState } from 'react'
import Recorder from '@/voice/Recorder'
import Spoken from '@/voice/Spoken'
import Rounds from '@/components/Rounds'
import Button from '@/components/Button'
import Notice from '@/components/Notice'
import SourceExhibit from '@/components/SourceExhibit'
import Waiting from '@/components/Waiting'
import { categoryLabel, difficultyLabel } from '@/lib/copy'
import { MAX_ANSWER_LENGTH, TOTAL_ROUNDS, TrialState } from '@/trial/store'
import { trialStore, useTrial } from '@/trial/useTrial'

export default function Courtroom() {
  const state = useTrial()
  const { question, pending, error } = state

  return (
    <div className="grid border-b-8 border-ink md:grid-cols-[120px_minmax(0,1fr)]">
      <div className="flex min-w-0 items-center justify-between gap-3 bg-ink px-5 py-2 text-paper md:block md:px-4 md:py-6 md:text-center">
        <span className="display block text-6xl md:text-[120px]" aria-hidden="true">{question?.number ?? '?'}</span>
        <span className="block min-w-0 break-words text-sm font-bold">
          {question ? <><span className="block">Round {question.number} of {question.total ?? TOTAL_ROUNDS}</span><span className="block capitalize">{question.importance ?? 'important'}</span></> : 'Next round'}
        </span>
      </div>

      <div className="min-w-0 space-y-6 p-5 md:p-8">
        {question && <Rounds round={question.number} />}
        {question ? (
          <Examination state={state} />
        ) : (
          <>
            <h1 tabIndex={-1} className="display text-6xl md:text-7xl">The court is preparing</h1>
            {pending === 'question' && <Waiting label="Drawing up your question" />}
            <Notice>
              <Button tone="outline" onClick={trialStore.reset}>Start new trial</Button>
            </Notice>
            {!pending && !error && <Button tone="blue" onClick={() => void trialStore.fetchQuestion()}>Get question</Button>}
          </>
        )}
      </div>
    </div>
  )
}

function Examination({ state }: { state: TrialState }) {
  const { draft, lockedAnswer, unconfirmedAnswer, pending, error } = state
  const question = state.question!
  const sending = pending === 'answer'
  const stale = error?.code === 'WRONG_STAGE'
  const expired = error?.code === 'TRIAL_NOT_FOUND'
  const edited = unconfirmedAnswer !== null && unconfirmedAnswer !== draft.trim()

  const [typed, setTyped] = useState(false)
  const [recording, setRecording] = useState(false)
  const typing = typed
  const showText = typed || !!draft || lockedAnswer !== null

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    void trialStore.submitAnswer()
  }

  return (
    <>
      <div className="space-y-3">
        <p className="font-bold">
          {categoryLabel[question.category]} question, {difficultyLabel[question.difficulty].toLowerCase()}
        </p>
        <h1 tabIndex={-1} className="max-w-[46ch] break-words text-2xl font-bold leading-snug md:text-3xl">
          {question.question}
        </h1>
      </div>

      <Spoken key={question.question_id} text={question.question} language={state.language} label="question" />

      <SourceExhibit question={question} />

      <form onSubmit={handleSubmit} className="space-y-4">
        <h2 className="display text-4xl">Your defence</h2>
        {!typing && lockedAnswer === null && !sending && !expired && (
          <Recorder key={question.question_id} language={state.language} hasTranscript={!!draft} onBusy={setRecording} />
        )}
        {lockedAnswer === null && !sending && (
          <Button tone="outline" onClick={() => setTyped(!typed)}>
            {typed ? 'Speak your answer instead' : 'Type your answer instead'}
          </Button>
        )}
        {showText && <label htmlFor="answer" className="block text-lg font-bold">{typed ? 'Your answer' : 'Check the transcript, edit it, then confirm'}</label>}
        {showText && <textarea
          id="answer"
          rows={7}
          maxLength={MAX_ANSWER_LENGTH}
          value={draft}
          readOnly={lockedAnswer !== null || sending}
          onChange={(e) => trialStore.setDraft(e.target.value)}
          aria-describedby="answer-help"
          placeholder="Explain it in your own words."
          className={`field resize-y text-lg leading-relaxed ${lockedAnswer !== null ? '!bg-concrete' : ''}`}
        />}
        {showText && <p id="answer-help" className={lockedAnswer !== null ? 'border-l-8 border-ultra pl-4 font-bold' : ''}>
          {lockedAnswer !== null
            ? 'The court has your answer on record, so it cannot be edited. Try again to have the same text judged.'
            : `${draft.length} of ${MAX_ANSWER_LENGTH} characters. The judge checks your answer against the source.`}
        </p>}

        <Notice>
          {stale && unconfirmedAnswer !== null && edited && (
            <Button tone="blue" onClick={() => void trialStore.resendUnconfirmed()}>Resend the answer sent first</Button>
          )}
          {stale && <Button tone="blue" onClick={() => void trialStore.fetchQuestion()}>Get next question</Button>}
          {(stale || expired) && <Button tone="outline" onClick={trialStore.reset}>Start new trial</Button>}
        </Notice>

        {sending && <Waiting label="The judge is weighing your answer" />}

        {showText && !expired && !error?.retryable && !sending && (
          <Button type="submit" tone="blue" disabled={pending !== null || recording || !draft.trim()} className="!text-3xl">
            {typed ? 'Submit answer' : 'Confirm and submit'}
          </Button>
        )}
      </form>
    </>
  )
}
