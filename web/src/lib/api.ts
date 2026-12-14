import createClient from "openapi-fetch"
import type { components, paths } from "./api-types"

export type GeocodeRequest = components["schemas"]["GeocodeRequest"]
export type GeocodeCandidate = components["schemas"]["GeocodeCandidate"]
export type GeocodeResponse = components["schemas"]["GeocodeCandidate"][]
export type JobCreateRequest = components["schemas"]["JobCreateRequest"]
export type JobCreateResponse = components["schemas"]["JobCreatedResponse"]
export type JobStatus = components["schemas"]["JobStatus"]
export type RouteFeature = components["schemas"]["RouteFeature"]
export type StartFeature = components["schemas"]["StartFeature"]
export type RoutesGeoJson = components["schemas"]["RoutesGeoJson"]
export type TileCacheStatus = components["schemas"]["TileCacheStatus"]
export type DataStatusResponse = components["schemas"]["DataStatusResponse"]
export type DataBuildRequest = components["schemas"]["DataBuildRequest"]
export type DataBuildResponse = components["schemas"]["DataBuildResponse"]
export type RouteSummary = components["schemas"]["RouteSummary"]
export type RouteStatus = RouteSummary["status"]
export type ChooseResponse = components["schemas"]["ChooseResponse"]
export type RunSummary = components["schemas"]["RunSummary"]
export type RunDetail = components["schemas"]["RunDetail"]
export type RunEvent = components["schemas"]["EventOut"]
export type RunCreatedResponse = components["schemas"]["RunCreatedResponse"]
export type RouteCandidate = components["schemas"]["RouteCandidateOut"]
export type EventUpdate = components["schemas"]["EventUpdate"]
export type EventLabel = NonNullable<EventUpdate["label"]>
export type LearnedItem = components["schemas"]["LearnedItemOut"]
export type LearningReport = components["schemas"]["LearningReportOut"]
export type AnswerSuggestion = components["schemas"]["SuggestionOut"]
export type RouteReview = components["schemas"]["RouteReviewOut"]
export type RouteVerdict = components["schemas"]["RouteVerdictOut"]
export type AiStatus = components["schemas"]["AiStatusOut"]
export type RunReview = components["schemas"]["RunReviewOut"]
export type MarkLabel = components["schemas"]["MarkRequest"]["label"]

/** The server fills in every job field but the start, so a caller may send just a part. */
export type JobCreateInput = Omit<Partial<JobCreateRequest>, "start"> & {
  start: JobCreateRequest["start"]
}

export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(status: number, message: string, detail?: unknown) {
    super(message)
    this.name = "ApiError"
    this.status = status
    this.detail = detail
  }
}

const rawApiBaseUrl =
  (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_API_BASE_URL ?? ""

export const API_BASE_URL = rawApiBaseUrl.replace(/\/+$/, "")

export function joinUrl(base: string, path: string): string {
  const normalizedBase = base.replace(/\/+$/, "")
  const normalizedPath = path.replace(/^\/+/, "")
  return normalizedPath ? `${normalizedBase}/${normalizedPath}` : normalizedBase || "/"
}

export const apiClient = createClient<paths>({
  baseUrl: API_BASE_URL,
  fetch: async (input: Request) => {
    const fixed = input.url.replace(/([^:]\/)\/+/g, "$1")
    if (fixed === input.url) return globalThis.fetch(input)
    const hasBody = input.method !== "GET" && input.method !== "HEAD"
    return globalThis.fetch(
      new Request(fixed, {
        method: input.method,
        headers: input.headers,
        body: hasBody ? await input.clone().arrayBuffer() : undefined,
        signal: input.signal,
      }),
    )
  },
})

function extractErrorMessage(error: unknown, fallback: string): string {
  if (typeof error === "object" && error !== null && "detail" in error) {
    const detail = (error as { detail?: unknown }).detail
    if (typeof detail === "string") {
      return detail
    }
    if (Array.isArray(detail) && detail.length > 0) {
      return detail
        .map((item) =>
          typeof item === "object" && item !== null && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : JSON.stringify(item),
        )
        .join("; ")
    }
  }
  return fallback
}

function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || result.data === undefined) {
    const message = extractErrorMessage(
      result.error,
      `Request failed with status ${result.response.status}`,
    )
    throw new ApiError(result.response.status, message, result.error)
  }
  return result.data
}

export async function fetchHealth() {
  return unwrap(await apiClient.GET("/api/health"))
}

export async function geocodeAddress(body: GeocodeRequest): Promise<GeocodeResponse> {
  return unwrap(await apiClient.POST("/api/geocode", { body }))
}

export async function createJob(body: JobCreateInput): Promise<JobCreateResponse> {
  return unwrap(await apiClient.POST("/api/jobs", { body: body as JobCreateRequest }))
}

export async function fetchJobStatus(jobId: string): Promise<JobStatus> {
  return unwrap(
    await apiClient.GET("/api/jobs/{job_id}", {
      params: { path: { job_id: jobId } },
    }),
  )
}

export async function fetchJobRoutes(jobId: string): Promise<RoutesGeoJson> {
  return unwrap(
    await apiClient.GET("/api/jobs/{job_id}/routes", {
      params: { path: { job_id: jobId } },
    }),
  )
}

export async function fetchDataStatus(): Promise<DataStatusResponse> {
  return unwrap(await apiClient.GET("/api/data/status"))
}

export async function triggerDataBuild(body: DataBuildRequest): Promise<DataBuildResponse> {
  return unwrap(await apiClient.POST("/api/data/build", { body }))
}

export async function fetchRoutes(statuses?: RouteStatus[]): Promise<RouteSummary[]> {
  return unwrap(
    await apiClient.GET("/api/routes", {
      params: {
        query: statuses && statuses.length > 0 ? { status: statuses } : {},
      },
    }),
  )
}

export async function renameRoute(
  routeId: string,
  userTitle: string | null,
): Promise<RouteSummary> {
  return unwrap(
    await apiClient.PATCH("/api/routes/{route_id}", {
      params: { path: { route_id: routeId } },
      body: { user_title: userTitle },
    }),
  )
}

export async function chooseRoute(routeId: string): Promise<ChooseResponse> {
  return unwrap(
    await apiClient.POST("/api/routes/{route_id}/choose", {
      params: { path: { route_id: routeId } },
    }),
  )
}

/** Upload an activity file; the answer carries the run id and the matching plan candidates. */
export async function uploadRun(file: File): Promise<RunCreatedResponse> {
  const form = new FormData()
  form.append("file", file)
  const response = await globalThis.fetch(joinUrl(API_BASE_URL, "/api/runs"), {
    method: "POST",
    body: form,
  })
  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new ApiError(
      response.status,
      extractErrorMessage(payload, `Request failed with status ${response.status}`),
      payload,
    )
  }
  return payload as RunCreatedResponse
}

export async function confirmRun(
  runId: string,
  routeId: string | null,
): Promise<RunCreatedResponse> {
  return unwrap(
    await apiClient.POST("/api/runs/{run_id}/confirm", {
      params: { path: { run_id: runId } },
      body: { route_id: routeId },
    }),
  )
}

export async function fetchRuns(): Promise<RunSummary[]> {
  return unwrap(await apiClient.GET("/api/runs"))
}

export async function fetchRun(runId: string): Promise<RunDetail> {
  return unwrap(
    await apiClient.GET("/api/runs/{run_id}", {
      params: { path: { run_id: runId } },
    }),
  )
}

export async function fetchRunStatus(runId: string): Promise<JobStatus> {
  return unwrap(
    await apiClient.GET("/api/runs/{run_id}/status", {
      params: { path: { run_id: runId } },
    }),
  )
}

export async function updateRunEvent(
  runId: string,
  eventId: number,
  body: EventUpdate,
): Promise<RunDetail> {
  return unwrap(
    await apiClient.PATCH("/api/runs/{run_id}/events/{event_id}", {
      params: { path: { run_id: runId, event_id: eventId } },
      body,
    }),
  )
}

/** The language model's idea of how to file the runner's own note; nothing is saved by it. */
export async function suggestEventAnswer(
  runId: string,
  eventId: number,
  note: string,
): Promise<AnswerSuggestion> {
  return unwrap(
    await apiClient.POST("/api/runs/{run_id}/events/{event_id}/suggest", {
      params: { path: { run_id: runId, event_id: eventId } },
      body: { note },
    }),
  )
}

export async function learnRun(runId: string): Promise<RunDetail> {
  return unwrap(
    await apiClient.POST("/api/runs/{run_id}/learn", {
      params: { path: { run_id: runId } },
    }),
  )
}

export async function rateRun(runId: string, rating: number | null): Promise<RunDetail> {
  return unwrap(
    await apiClient.PUT("/api/runs/{run_id}/rating", {
      params: { path: { run_id: runId } },
      body: { rating },
    }),
  )
}

export async function markRunPlace(
  runId: string,
  place: { lat: number; lon: number; label: MarkLabel },
): Promise<RunDetail> {
  return unwrap(
    await apiClient.POST("/api/runs/{run_id}/marks", {
      params: { path: { run_id: runId } },
      body: place,
    }),
  )
}

export async function deleteRunMark(runId: string, eventId: number): Promise<RunDetail> {
  return unwrap(
    await apiClient.DELETE("/api/runs/{run_id}/marks/{event_id}", {
      params: { path: { run_id: runId, event_id: eventId } },
    }),
  )
}

export async function reanalyseRun(runId: string): Promise<void> {
  unwrap(
    await apiClient.POST("/api/runs/{run_id}/reanalyse", {
      params: { path: { run_id: runId } },
    }),
  )
}

export async function deleteRun(runId: string): Promise<void> {
  const result = await apiClient.DELETE("/api/runs/{run_id}", {
    params: { path: { run_id: runId } },
  })
  if (result.error !== undefined) {
    throw new ApiError(
      result.response.status,
      extractErrorMessage(result.error, "Záznam se nepodařilo smazat."),
      result.error,
    )
  }
}

export async function fetchLearningReport(): Promise<LearningReport> {
  return unwrap(await apiClient.GET("/api/learned/report"))
}

export async function fetchLearned(): Promise<LearnedItem[]> {
  return unwrap(await apiClient.GET("/api/learned"))
}

export async function setLearnedEnabled(itemId: string, enabled: boolean): Promise<LearnedItem> {
  return unwrap(
    await apiClient.PATCH("/api/learned/{item_id}", {
      params: { path: { item_id: itemId } },
      body: { enabled },
    }),
  )
}

export async function deleteLearned(itemId: string): Promise<void> {
  const result = await apiClient.DELETE("/api/learned/{item_id}", {
    params: { path: { item_id: itemId } },
  })
  if (result.error !== undefined) {
    throw new ApiError(
      result.response.status,
      extractErrorMessage(result.error, "Poznatek se nepodařilo smazat."),
      result.error,
    )
  }
}

export function jobEventsUrl(jobId: string): string {
  return joinUrl(API_BASE_URL, `/api/jobs/${encodeURIComponent(jobId)}/events`)
}

export function routeGpxUrl(routeId: string): string {
  return joinUrl(API_BASE_URL, `/api/routes/${encodeURIComponent(routeId)}.gpx`)
}

export function jobRoutesZipUrl(jobId: string): string {
  return joinUrl(API_BASE_URL, `/api/jobs/${encodeURIComponent(jobId)}/routes.zip`)
}

export async function fetchRouteReview(jobId: string): Promise<RouteReview | null> {
  return unwrap(
    await apiClient.GET("/api/jobs/{job_id}/review", {
      params: { path: { job_id: jobId } },
    }),
  )
}

export async function requestRouteReview(jobId: string, fresh = false): Promise<RouteReview> {
  return unwrap(
    await apiClient.POST("/api/jobs/{job_id}/review", {
      params: { path: { job_id: jobId } },
      body: { fresh },
    }),
  )
}

export async function fetchAiStatus(): Promise<AiStatus> {
  return unwrap(await apiClient.GET("/api/ai/status"))
}

export async function fetchRunReview(runId: string): Promise<RunReview | null> {
  return unwrap(
    await apiClient.GET("/api/runs/{run_id}/review", {
      params: { path: { run_id: runId } },
    }),
  )
}

export async function requestRunReview(runId: string, fresh = false): Promise<RunReview> {
  return unwrap(
    await apiClient.POST("/api/runs/{run_id}/review", {
      params: { path: { run_id: runId } },
      body: { fresh },
    }),
  )
}
