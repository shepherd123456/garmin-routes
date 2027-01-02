import { useQueryClient } from "@tanstack/react-query"
import { useCallback } from "react"
import { useJobEvents } from "@kit"
import { jobEventsUrl, type JobStatus } from "@/lib/api"
import { queryKeys, useJobStatusQuery } from "@/lib/queries"
import { isNotFoundError } from "../utils"

interface UseJobProgressResult {
  status: JobStatus | undefined
  isLoading: boolean
  error: Error | null
  isNotFound: boolean
  retry: () => void
}

function parseJobStatusEvent(raw: string): JobStatus | null {
  try {
    const parsed: unknown = JSON.parse(raw)
    if (
      typeof parsed === "object" &&
      parsed !== null &&
      "state" in parsed &&
      "progress" in parsed
    ) {
      return parsed as JobStatus
    }
    return null
  } catch {
    return null
  }
}

export const RECONNECT_DELAY_MS = 3000

export function useJobProgress(jobId: string | undefined): UseJobProgressResult {
  const queryClient = useQueryClient()
  const statusQuery = useJobStatusQuery(jobId)
  const { refetch } = statusQuery

  const currentState = statusQuery.data?.state
  const isTerminal = currentState === "done" || currentState === "error"
  const isNotFound = isNotFoundError(statusQuery.error)

  const { retry: reconnect } = useJobEvents<JobStatus>(
    jobId && !isTerminal && !isNotFound ? jobEventsUrl(jobId) : null,
    {
      events: ["status"],
      parse: parseJobStatusEvent,
      isDone: (next) => next.state === "done",
      isError: (next) => next.state === "error",
      onEvent: (next) => {
        if (jobId) queryClient.setQueryData(queryKeys.jobStatus(jobId), next)
      },
      onDisconnect: () => void refetch(),
      // The job may still be running (server restart, sleep): try again after a fixed pause.
      reconnect: { baseMs: RECONNECT_DELAY_MS, maxMs: RECONNECT_DELAY_MS },
    },
  )

  const retry = useCallback(() => {
    reconnect()
    void refetch()
  }, [reconnect, refetch])

  return {
    status: statusQuery.data,
    isLoading: statusQuery.isLoading,
    error: statusQuery.error,
    isNotFound,
    retry,
  }
}
