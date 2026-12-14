import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  chooseRoute,
  confirmRun,
  createJob,
  deleteLearned,
  deleteRun,
  reanalyseRun,
  rateRun,
  markRunPlace,
  deleteRunMark,
  type MarkLabel,
  fetchDataStatus,
  fetchAiStatus,
  fetchHealth,
  fetchJobRoutes,
  fetchJobStatus,
  fetchLearned,
  fetchLearningReport,
  fetchRouteReview,
  fetchRoutes,
  fetchRun,
  fetchRunReview,
  fetchRunStatus,
  fetchRuns,
  geocodeAddress,
  learnRun,
  renameRoute,
  requestRouteReview,
  requestRunReview,
  setLearnedEnabled,
  triggerDataBuild,
  updateRunEvent,
  uploadRun,
  type DataBuildRequest,
  type EventUpdate,
  type GeocodeRequest,
  type JobCreateInput,
  type RouteStatus,
} from "./api"

export const queryKeys = {
  health: ["health"] as const,
  jobStatus: (jobId: string) => ["jobs", jobId, "status"] as const,
  jobRoutes: (jobId: string) => ["jobs", jobId, "routes"] as const,
  dataStatus: ["data", "status"] as const,
  routes: (statuses?: RouteStatus[]) => ["routes", statuses ?? []] as const,
  runs: ["runs"] as const,
  run: (runId: string) => ["runs", runId] as const,
  runStatus: (runId: string) => ["runs", runId, "status"] as const,
  learned: ["learned"] as const,
  learningReport: ["learned", "report"] as const,
  routeReview: (jobId: string) => ["jobs", jobId, "review"] as const,
  aiStatus: ["ai", "status"] as const,
  runReview: (runId: string) => ["runs", runId, "review"] as const,
}

export function useHealthQuery() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: fetchHealth,
  })
}

/** The server's CARTO basemap key, or null when that basemap is not offered. */
export function useCartoKey(): string | null {
  return useHealthQuery().data?.carto_key ?? null
}

/** True when the server runs in public mode (personal pages and actions are switched off). */
export function usePublicMode(): boolean {
  const health = useHealthQuery()
  return health.data?.public ?? false
}

/** True when the AI gate is configured, so planned loops can get an AI review. */
export function useAiReviewEnabled(): boolean {
  const health = useHealthQuery()
  return health.data?.ai_review ?? false
}

/** The stored AI review of a job's loops (null until one was asked for). */
export function useRouteReviewQuery(jobId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.routeReview(jobId ?? ""),
    queryFn: () => fetchRouteReview(jobId!),
    enabled: Boolean(jobId) && enabled,
  })
}

/** Ask the AI gate for a review; the answer replaces the stored one in the cache. */
export function useRequestRouteReviewMutation(jobId: string | undefined) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (fresh: boolean) => requestRouteReview(jobId!, fresh),
    onSuccess: (review) => {
      queryClient.setQueryData(queryKeys.routeReview(jobId ?? ""), review)
      void queryClient.invalidateQueries({ queryKey: queryKeys.aiStatus })
    },
  })
}

/** The stored AI debrief of a run (null until one was asked for). */
export function useRunReviewQuery(runId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.runReview(runId ?? ""),
    queryFn: () => fetchRunReview(runId!),
    enabled: Boolean(runId) && enabled,
  })
}

/** Ask the AI gate to debrief a run; the answer replaces the stored one in the cache. */
export function useRequestRunReviewMutation(runId: string | undefined) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (fresh: boolean) => requestRunReview(runId!, fresh),
    onSuccess: (review) => {
      queryClient.setQueryData(queryKeys.runReview(runId ?? ""), review)
      void queryClient.invalidateQueries({ queryKey: queryKeys.aiStatus })
    },
  })
}

/** Whether the AI gate answers and what this app spent through it. */
export function useAiStatusQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.aiStatus,
    queryFn: fetchAiStatus,
    enabled,
    staleTime: 30_000,
  })
}

/** True when a language model is configured, so own notes can get a suggested answer. */
export function useLlmEnabled(): boolean {
  const health = useHealthQuery()
  return health.data?.llm ?? false
}

export function useGeocodeMutation() {
  return useMutation({
    mutationFn: (payload: GeocodeRequest) => geocodeAddress(payload),
  })
}

export function useCreateJobMutation() {
  return useMutation({
    mutationFn: (payload: JobCreateInput) => createJob(payload),
  })
}

export function useJobStatusQuery(jobId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.jobStatus(jobId ?? ""),
    queryFn: () => fetchJobStatus(jobId!),
    enabled: Boolean(jobId),
  })
}

export function useJobRoutesQuery(jobId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.jobRoutes(jobId ?? ""),
    queryFn: () => fetchJobRoutes(jobId!),
    enabled: Boolean(jobId) && enabled,
  })
}

export function useDataStatusQuery() {
  return useQuery({
    queryKey: queryKeys.dataStatus,
    queryFn: fetchDataStatus,
  })
}

export function useBuildDataMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: DataBuildRequest) => triggerDataBuild(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.dataStatus })
    },
  })
}

/** One query per job, so every route card can draw its own line from its job's GeoJSON. */
export function useJobRoutesQueries(jobIds: string[]) {
  return useQueries({
    queries: jobIds.map((jobId) => ({
      queryKey: queryKeys.jobRoutes(jobId),
      queryFn: () => fetchJobRoutes(jobId),
      staleTime: 5 * 60 * 1000,
    })),
  })
}

export function useRoutesQuery(statuses?: RouteStatus[], enabled = true) {
  return useQuery({
    queryKey: queryKeys.routes(statuses),
    queryFn: () => fetchRoutes(statuses),
    enabled,
  })
}

export function useRenameRouteMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { routeId: string; userTitle: string | null }) =>
      renameRoute(payload.routeId, payload.userTitle),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["routes"] })
    },
  })
}

export function useChooseRouteMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (routeId: string) => chooseRoute(routeId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["routes"] })
    },
  })
}

export function useUploadRunMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (file: File) => uploadRun(file),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs })
    },
  })
}

export function useConfirmRunMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { runId: string; routeId: string | null }) =>
      confirmRun(payload.runId, payload.routeId),
    onSuccess: (_data, payload) => {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.run(payload.runId),
      })
      void queryClient.invalidateQueries({ queryKey: ["routes"] })
    },
  })
}

export function useRunsQuery(enabled = true) {
  return useQuery({ queryKey: queryKeys.runs, queryFn: fetchRuns, enabled })
}

export function useRunQuery(runId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.run(runId ?? ""),
    queryFn: () => fetchRun(runId!),
    enabled: Boolean(runId) && enabled,
  })
}

/** Polls while the analysis runs; stops as soon as it is done or has failed. */
export function useRunStatusQuery(runId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.runStatus(runId ?? ""),
    queryFn: () => fetchRunStatus(runId!),
    enabled: Boolean(runId) && enabled,
    refetchInterval: (query) => {
      const state = query.state.data?.state
      return state === "done" || state === "error" ? false : 1500
    },
  })
}

export function useUpdateRunEventMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { runId: string; eventId: number; body: EventUpdate }) =>
      updateRunEvent(payload.runId, payload.eventId, payload.body),
    onSuccess: (_data, payload) => {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.run(payload.runId),
      })
    },
  })
}

export function useLearnRunMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) => learnRun(runId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["routes"] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.learned })
    },
  })
}

/** A place the runner marks on the map of a run; it teaches the planner right away. */
export function useMarkPlaceMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      runId,
      lat,
      lon,
      label,
    }: {
      runId: string
      lat: number
      lon: number
      label: MarkLabel
    }) => markRunPlace(runId, { lat, lon, label }),
    onSuccess: (run) => {
      queryClient.setQueryData(queryKeys.run(run.id), run)
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs, exact: true })
      void queryClient.invalidateQueries({ queryKey: queryKeys.learningReport })
    },
  })
}

export function useDeleteMarkMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ runId, eventId }: { runId: string; eventId: number }) =>
      deleteRunMark(runId, eventId),
    onSuccess: (run) => {
      queryClient.setQueryData(queryKeys.run(run.id), run)
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs, exact: true })
      void queryClient.invalidateQueries({ queryKey: queryKeys.learningReport })
    },
  })
}

export function useRateRunMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ runId, rating }: { runId: string; rating: number | null }) =>
      rateRun(runId, rating),
    onSuccess: (run) => {
      queryClient.setQueryData(queryKeys.run(run.id), run)
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs, exact: true })
      void queryClient.invalidateQueries({ queryKey: queryKeys.learningReport })
    },
  })
}

export function useReanalyseRunMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) => reanalyseRun(runId),
    onSuccess: (_data, runId) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.run(runId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs })
    },
  })
}

export function useDeleteRunMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) => deleteRun(runId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs })
    },
  })
}

export function useLearningReportQuery() {
  return useQuery({
    queryKey: queryKeys.learningReport,
    queryFn: fetchLearningReport,
  })
}

export function useLearnedQuery() {
  return useQuery({ queryKey: queryKeys.learned, queryFn: fetchLearned })
}

export function useSetLearnedEnabledMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { itemId: string; enabled: boolean }) =>
      setLearnedEnabled(payload.itemId, payload.enabled),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.learned })
    },
  })
}

export function useDeleteLearnedMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (itemId: string) => deleteLearned(itemId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.learned })
    },
  })
}
