
import ExamSettings from '@/components/ExamSettings'
import { FormEvent, useState } from 'react'
import Button from '@/components/Button'
import Notice from '@/components/Notice'
import StartOver from '@/components/StartOver'
import Waiting from '@/components/Waiting'
import { isGithubRepoUrl } from '@/lib/copy'
import { trialStore, useTrial } from '@/trial/useTrial'

const proceedings = [
  ['You submit', 'A public GitHub repository. Its Python source is read, never run.'],
  ['You answer', 'Three rounds of questions drawn from functions in that code.'],
  ['The court rules', 'A verdict and score for each answer, checked against the source.'],
] as const

export default function Landing() {
  const { pending, language, progress } = useTrial()
  const [url, setUrl] = useState('')
  const [invalid, setInvalid] = useState(false)

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const value = url.trim()
    if (!isGithubRepoUrl(value)) {
      trialStore.dismissError()
      setInvalid(true)
      return
    }
    setInvalid(false)
    void trialStore.createTrial(value)
  }

  return (
    <>
      <div className="brand-ticker border-b-[3px] border-ink py-4">
        <div
          className="brand-ticker-track"
          aria-hidden="true"
        >
          <span>
            Bring a public Python repository. Answer for what is in it.
          </span>
          <span>
            Bring a public Python repository. Answer for what is in it.
          </span>
        </div>
        <p className="sr-only">
          Bring a public Python repository. Answer for what is in it.
        </p>
      </div>

      <div className="grid border-b-[3px] border-ink lg:grid-cols-2">
        <section className="flex min-h-[320px] min-w-0 items-center justify-center overflow-hidden border-b-[3px] border-ink px-3 py-12 md:min-h-[420px] md:px-5 lg:min-h-[560px] lg:border-b-0 lg:border-r-[3px]">
          <h1
            tabIndex={-1}
            className="display w-full text-center text-[clamp(5rem,10.5vw,12rem)] leading-[0.82] tracking-[-0.035em]"
          >
            <span className="wipe block whitespace-nowrap">You are</span>
            <span className="wipe block whitespace-nowrap [animation-delay:120ms]">summoned</span>
          </h1>
        </section>

        <form
          noValidate
          onSubmit={handleSubmit}
          className="on-dark min-w-0 space-y-4 bg-ultra p-5 text-paper md:p-8"
        >
          <label htmlFor="repo" className="block text-lg font-bold">
            Public GitHub repository URL
          </label>

          <input
            id="repo"
            type="url"
            inputMode="url"
            autoComplete="url"
            maxLength={500}
            spellCheck={false}
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            readOnly={pending !== null}
            aria-invalid={invalid}
            aria-describedby={invalid ? 'repo-error' : undefined}
            placeholder="https://github.com/owner/repo"
            className="field text-lg"
          />

          {invalid && (
            <p
              id="repo-error"
              role="alert"
              className="border-[3px] border-ink bg-paper p-3 font-bold text-ink"
            >
              Enter a full address such as https://github.com/owner/repo
            </p>
          )}

          <fieldset disabled={pending !== null}>
            <legend className="mb-2 text-lg font-bold">
              Language of the trial
            </legend>

            <div className="grid grid-cols-3 border-[3px] border-paper">
              {(['hinglish', 'english', 'hindi'] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  aria-pressed={language === option}
                  onClick={() => trialStore.setLanguage(option)}
                  className={`min-h-11 font-bold capitalize ${
                    language === option ? 'bg-paper text-ink' : ''
                  }`}
                >
                  {option}
                </button>
              ))}
            </div>
          </fieldset>

          <ExamSettings />

          <Button
            type="submit"
            disabled={pending !== null}
            className="w-full !text-4xl"
          >
            {pending === 'create' ? 'Reading repository' : 'Open trial'}
          </Button>

          <div className="space-y-4 text-ink">
            {pending === 'create' && (
              <>
                <Waiting label="Fetching and analysing your code" />
                <p role="status" className="font-bold">{progress}</p>
                <div className="bg-paper p-3">
                  <StartOver />
                </div>
              </>
            )}
            <Notice />
          </div>
        </form>
      </div>

      <section aria-labelledby="proceedings">
        <h2 id="proceedings" className="sr-only">
          How a trial runs
        </h2>
        <ol className="md:grid md:grid-cols-3">
          {proceedings.map(([title, body], index) => (
            <li
              key={title}
              className="reveal grid border-b-[3px] border-ink px-5 py-3 md:px-8"
            >
              <span
                className="display mr-3 text-3xl text-ultra"
                aria-hidden="true"
              >
                {index + 1}
              </span>
              <h3 className="display inline text-3xl">{title}</h3>
              <p className="text-base">{body}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}
