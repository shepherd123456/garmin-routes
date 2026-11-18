import { create } from "zustand"
import { devtools, persist } from "zustand/middleware"

export type RouteProfile = "nature" | "mixed" | "far"
export type BasemapId = "openfreemap" | "opentopomap" | "esri"
export type ThemePreference = "system" | "light" | "dark"

export const ALL_PROFILES: readonly RouteProfile[] = ["nature", "mixed", "far"]

export interface UiState {
  selectedRouteId: string | null
  visibleProfiles: RouteProfile[]
  basemap: BasemapId
  theme: ThemePreference
  setSelectedRouteId: (routeId: string | null) => void
  toggleProfile: (profile: RouteProfile) => void
  setVisibleProfiles: (profiles: RouteProfile[]) => void
  setBasemap: (basemap: BasemapId) => void
  setTheme: (theme: ThemePreference) => void
}

export const useUiStore = create<UiState>()(
  devtools(
    persist(
      (set) => ({
        selectedRouteId: null,
        visibleProfiles: [...ALL_PROFILES],
        basemap: "openfreemap",
        theme: "system",
        setSelectedRouteId: (routeId) => set({ selectedRouteId: routeId }),
        toggleProfile: (profile) =>
          set((state) => {
            const exists = state.visibleProfiles.includes(profile)
            return {
              visibleProfiles: exists
                ? state.visibleProfiles.filter((item) => item !== profile)
                : [...state.visibleProfiles, profile],
            }
          }),
        setVisibleProfiles: (profiles) => set({ visibleProfiles: profiles }),
        setBasemap: (basemap) => set({ basemap }),
        setTheme: (theme) => set({ theme }),
      }),
      {
        name: "garmin-routes-ui",
        partialize: (state) => ({
          theme: state.theme,
          basemap: state.basemap,
        }),
      },
    ),
    { name: "UiStore", enabled: import.meta.env.DEV },
  ),
)
