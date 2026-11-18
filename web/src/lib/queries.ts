import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  createJob,
  fetchDataStatus,
  fetchHealth,
  fetchJobRoutes,
  fetchJobStatus,
  geocodeAddress,
  triggerDataBuild,
  type DataBuildRequest,
  type GeocodeRequest,
  type JobCreateRequest,
} from "./api"

export const queryKeys = {
  health: ["health"] as const,
  jobStatus: (jobId: string) => ["jobs", jobId, "status"] as const,
  jobRoutes: (jobId: string) => ["jobs", jobId, "routes"] as const,
  dataStatus: ["data", "status"] as const,
}

export function useHealthQuery() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: fetchHealth,
  })
}

export function useGeocodeMutation() {
  return useMutation({
    mutationFn: (payload: GeocodeRequest) => geocodeAddress(payload),
  })
}

export function useCreateJobMutation() {
  return useMutation({
    mutationFn: (payload: JobCreateRequest) => createJob(payload),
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
