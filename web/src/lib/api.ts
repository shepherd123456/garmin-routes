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

export async function createJob(body: JobCreateRequest): Promise<JobCreateResponse> {
  return unwrap(await apiClient.POST("/api/jobs", { body }))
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

export async function triggerDataBuild(
  body: DataBuildRequest,
): Promise<DataBuildResponse> {
  return unwrap(await apiClient.POST("/api/data/build", { body }))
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

