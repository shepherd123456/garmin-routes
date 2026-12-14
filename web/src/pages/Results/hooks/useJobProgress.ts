import { useQueryClient } from "@tanstack/react-query"
import { useCallback, useEffect, useState } from "react"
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
  const [retryTick, setRetryTick] = useState(0)

  const currentState = statusQuery.data?.state
  const isTerminal = currentState === "done" || currentState === "error"
  const isNotFound = isNotFoundError(statusQuery.error)

  useEffect(() => {
    if (!jobId || isTerminal || isNotFound || typeof EventSource === "undefined") {
      return
    }

    const source = new EventSource(jobEventsUrl(jobId))
    let reconnect: ReturnType<typeof setTimeout> | undefined

    const handlePayload = (event: MessageEvent<string>) => {
      const next = parseJobStatusEvent(event.data)
      if (!next) return
      queryClient.setQueryData(queryKeys.jobStatus(jobId), next)
      if (next.state === "done" || next.state === "error") {
        source.close()
      }
    }

    source.onmessage = handlePayload
    source.addEventListener("status", handlePayload)
    source.onerror = () => {
      source.close()
      void refetch()
      // The job may still be running (server restart, sleep, a dropped connection): listen
      // again after a pause, so the page never stays on "running" for good.
      reconnect = setTimeout(() => setRetryTick((prev) => prev + 1), RECONNECT_DELAY_MS)
    }

    return () => {
      source.close()
      clearTimeout(reconnect)
    }
  }, [jobId, isTerminal, isNotFound, retryTick, queryClient, refetch])

  const retry = useCallback(() => {
    setRetryTick((prev) => prev + 1)
    void refetch()
  }, [refetch])

  return {
    status: statusQuery.data,
    isLoading: statusQuery.isLoading,
    error: statusQuery.error,
    isNotFound,
    retry,
  }
}
