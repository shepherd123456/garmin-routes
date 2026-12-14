import { create } from "zustand"
import { devtools, persist } from "zustand/middleware"

export type RouteProfile = "nature" | "mixed" | "far"
export type BasemapId = "osm" | "opentopomap" | "esri" | "carto"
export type ThemePreference = "system" | "light" | "dark"

function normalizeBasemap(value: unknown): BasemapId {
  return value === "osm" || value === "opentopomap" || value === "esri" || value === "carto"
    ? value
    : "osm"
}

function normalizeTheme(value: unknown): ThemePreference {
  return value === "system" || value === "light" || value === "dark" ? value : "system"
}

export const ALL_PROFILES: readonly RouteProfile[] = ["nature", "mixed", "far"]

export interface UiState {
  selectedRouteId: string | null
  showOtherRoutes: boolean
  visibleProfiles: RouteProfile[]
  basemap: BasemapId
  theme: ThemePreference
  /** Whether new searches take earlier runs into account; the "Co se naučilo" switch sets it. */
  useLearning: boolean
  /** The "Jak to funguje" strip was dismissed with "Rozumím, skrýt". */
  howItWorksDismissed: boolean
  setSelectedRouteId: (routeId: string | null) => void
  setShowOtherRoutes: (value: boolean) => void
  toggleProfile: (profile: RouteProfile) => void
  setVisibleProfiles: (profiles: RouteProfile[]) => void
  setBasemap: (basemap: BasemapId) => void
  setTheme: (theme: ThemePreference) => void
  setUseLearning: (value: boolean) => void
  setHowItWorksDismissed: (value: boolean) => void
}

export const useUiStore = create<UiState>()(
  devtools(
    persist(
      (set) => ({
        selectedRouteId: null,
        showOtherRoutes: false,
        visibleProfiles: [...ALL_PROFILES],
        basemap: "osm",
        theme: "system",
        useLearning: true,
        howItWorksDismissed: false,
        setSelectedRouteId: (routeId) => set({ selectedRouteId: routeId }),
        setShowOtherRoutes: (value) => set({ showOtherRoutes: value }),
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
        setUseLearning: (value) => set({ useLearning: value }),
        setHowItWorksDismissed: (value) => set({ howItWorksDismissed: value }),
      }),
      {
        name: "garmin-routes-ui-v2",
        version: 2,
        partialize: (state) => ({
          theme: state.theme,
          basemap: state.basemap,
          useLearning: state.useLearning,
          howItWorksDismissed: state.howItWorksDismissed,
        }),
        migrate: (persistedState) => {
          const state =
            typeof persistedState === "object" && persistedState !== null
              ? (persistedState as Record<string, unknown>)
              : {}
          return {
            ...state,
            basemap: normalizeBasemap(state.basemap),
            theme: normalizeTheme(state.theme),
            useLearning: state.useLearning !== false,
            howItWorksDismissed: state.howItWorksDismissed === true,
          }
        },
      },
    ),
    { name: "UiStore", enabled: import.meta.env.DEV },
  ),
)
