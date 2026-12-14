import { useEffect, useRef, useState } from "react"
import { useNavigate, useSearchParams } from "react-router"
import { HowItWorksStrip } from "@/components/HowItWorksStrip"
import { suggestEventAnswer, type RouteCandidate } from "@/lib/api"
import { fileTypeError, friendlyError, type FriendlyError } from "@/lib/friendlyError"
import {
  useConfirmRunMutation,
  useLearnRunMutation,
  useLlmEnabled,
  useRoutesQuery,
  useRunQuery,
  useRunStatusQuery,
  useUpdateRunEventMutation,
  useUploadRunMutation,
} from "@/lib/queries"
import { eventsToAsk, unansweredCount } from "@/lib/runs"
import { cn } from "@/lib/utils"
import { DropZone } from "./components/DropZone"
import { EventsStep, type EventsResult } from "./components/EventsStep"
import { ProgressStep } from "./components/ProgressStep"
import { ProposalStep } from "./components/ProposalStep"
import { SummaryStep } from "./components/SummaryStep"
import { UPLOAD_COPY } from "./copy"
import { formatFileSize } from "./files"

type Step = 1 | 2 | 3 | 4 | 5

export function UploadPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const presetRoute = params.get("route")

  const [step, setStep] = useState<Step>(1)
  const [runId, setRunId] = useState<string | null>(null)
  const [candidates, setCandidates] = useState<RouteCandidate[]>([])
  const [actual, setActual] = useState<unknown>(null)
  const [dropError, setDropError] = useState<FriendlyError | null>(null)
  const [confirmError, setConfirmError] = useState<FriendlyError | null>(null)
  const [picked, setPicked] = useState<{ name: string; size: number } | null>(null)
  const [questionIds, setQuestionIds] = useState<number[]>([])
  const [totalFound, setTotalFound] = useState(0)
  const [result, setResult] = useState<EventsResult>({ answered: 0, skipped: 0 })
  const learnedFor = useRef<string | null>(null)
  const lastChoice = useRef<string | null>(null)

  const routesQuery = useRoutesQuery()
  const upload = useUploadRunMutation()
  const confirm = useConfirmRunMutation()
  const updateEvent = useUpdateRunEventMutation()
  const learn = useLearnRunMutation()
  const llmEnabled = useLlmEnabled()

  const statusQuery = useRunStatusQuery(runId ?? undefined, step === 3)
  const analysisDone = statusQuery.data?.state === "done"
  const runQuery = useRunQuery(runId ?? undefined, step >= 3 && analysisDone)
  const run = runQuery.data

  const confirmRoute = async (id: string, routeId: string | null): Promise<boolean> => {
    setConfirmError(null)
    lastChoice.current = routeId
    try {
      await confirm.mutateAsync({ runId: id, routeId })
      setStep(3)
      return true
    } catch (error) {
      setConfirmError(friendlyError(error))
      setStep(2)
      return false
    }
  }

  const handleFile = async (file: File) => {
    setDropError(null)
    setConfirmError(null)
    setPicked({ name: file.name, size: file.size })
    try {
      const created = await upload.mutateAsync(file)
      setRunId(created.run_id)
      setCandidates(created.candidates)
      setActual(created.actual ?? null)
      if (presetRoute) {
        // The route came from the link, so there is nothing to propose.
        await confirmRoute(created.run_id, presetRoute)
      } else {
        setStep(2)
      }
    } catch (error) {
      setPicked(null)
      setDropError(friendlyError(error))
    }
  }

  // Once the analysis is done, ask about the events, or go straight to the summary.
  useEffect(() => {
    if (step !== 3 || !run || !analysisDone) return
    const ids = eventsToAsk(run.events).map((event) => event.id)
    if (ids.length > 0) {
      setQuestionIds(ids)
      setTotalFound(unansweredCount(run.events))
      setStep(4)
    } else {
      setResult({ answered: 0, skipped: 0 })
      setStep(5)
    }
  }, [step, run, analysisDone])

  // Entering the summary saves what was learned, once per run.
  const { mutate: saveLearning } = learn
  useEffect(() => {
    if (step !== 5 || !runId || learnedFor.current === runId) return
    learnedFor.current = runId
    saveLearning(runId)
  }, [step, runId, saveLearning])

  const reset = () => {
    setStep(1)
    setRunId(null)
    setCandidates([])
    setActual(null)
    setDropError(null)
    setConfirmError(null)
    setPicked(null)
    setQuestionIds([])
    setResult({ answered: 0, skipped: 0 })
    upload.reset()
    confirm.reset()
    learn.reset()
    if (presetRoute) void navigate("/upload", { replace: true })
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <HowItWorksStrip />

      <div>
        <h1 className="text-2xl font-bold tracking-tight">{UPLOAD_COPY.pageTitle}</h1>
        <p className="text-sm text-muted-foreground">{UPLOAD_COPY.subtitle}</p>
      </div>

      <ol className="flex flex-wrap gap-2 text-xs" aria-label="Postup">
        {UPLOAD_COPY.steps.map((label, index) => {
          const number = index + 1
          return (
            <li
              key={label}
              aria-current={number === step ? "step" : undefined}
              className={cn(
                "rounded-full border px-3 py-1",
                number === step
                  ? "border-primary bg-primary text-primary-foreground"
                  : number < step
                    ? "text-foreground"
                    : "text-muted-foreground",
              )}
            >
              {number}. {label}
            </li>
          )
        })}
      </ol>

      {picked && !dropError ? (
        <p className="text-sm text-muted-foreground" data-testid="picked-file">
          {UPLOAD_COPY.drop.picked(picked.name, formatFileSize(picked.size))}{" "}
          {UPLOAD_COPY.drop.privacy}
        </p>
      ) : null}

      {step === 1 ? (
        <DropZone
          busy={upload.isPending || confirm.isPending}
          error={dropError ?? confirmError}
          onFile={(file) => void handleFile(file)}
          onReject={() => {
            setConfirmError(null)
            setDropError(fileTypeError())
          }}
          onRetry={() => {
            setDropError(null)
            setConfirmError(null)
          }}
        />
      ) : null}

      {step === 2 && runId ? (
        <ProposalStep
          candidates={candidates}
          routes={routesQuery.data ?? []}
          actual={actual}
          busy={confirm.isPending}
          error={confirmError}
          onConfirm={(routeId) => void confirmRoute(runId, routeId)}
          onRetry={() => void confirmRoute(runId, lastChoice.current)}
        />
      ) : null}

      {step === 3 ? (
        <ProgressStep
          status={statusQuery.data}
          loadError={statusQuery.error ?? runQuery.error}
          onRetry={reset}
        />
      ) : null}

      {step === 4 && run ? (
        <EventsStep
          run={run}
          questionIds={questionIds}
          totalFound={totalFound}
          onAnswer={(eventId, body) => updateEvent.mutateAsync({ runId: run.id, eventId, body })}
          onSuggest={
            llmEnabled ? (eventId, note) => suggestEventAnswer(run.id, eventId, note) : undefined
          }
          onFinish={(finished) => {
            setResult(finished)
            setStep(5)
          }}
        />
      ) : null}

      {step === 5 && run ? (
        <SummaryStep
          run={run}
          result={result}
          saving={learn.isPending}
          saveFailed={learn.isError}
          onAnother={reset}
        />
      ) : null}
    </div>
  )
}

export default UploadPage
