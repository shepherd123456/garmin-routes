import { beforeEach, describe, expect, it } from "vitest"
import { useUiStore } from "./ui"

describe("useUiStore", () => {
  beforeEach(() => {
    localStorage.clear()
    useUiStore.setState(useUiStore.getInitialState(), true)
  })

  it("has expected defaults and updates transient and persisted slices", () => {
    const initial = useUiStore.getState()
    expect(initial.selectedRouteId).toBeNull()
    expect(initial.visibleProfiles).toEqual(["nature", "mixed", "far"])
    expect(initial.basemap).toBe("osm")
    expect(initial.theme).toBe("system")
    expect(initial.useLearning).toBe(true)

    initial.setSelectedRouteId("job1-nature-1")
    initial.toggleProfile("mixed")
    initial.setBasemap("opentopomap")
    initial.setTheme("dark")
    initial.setUseLearning(false)

    const updated = useUiStore.getState()
    expect(updated.selectedRouteId).toBe("job1-nature-1")
    expect(updated.visibleProfiles).toEqual(["nature", "far"])
    expect(updated.basemap).toBe("opentopomap")
    expect(updated.theme).toBe("dark")

    const persistedRaw = localStorage.getItem("garmin-routes-ui-v2")
    expect(persistedRaw).not.toBeNull()
    const persisted = JSON.parse(persistedRaw!) as { state: Record<string, unknown> }
    expect(persisted.state).toEqual({
      theme: "dark",
      basemap: "opentopomap",
      useLearning: false,
      howItWorksDismissed: false,
    })
  })

  it("resets cleanly between tests", () => {
    const state = useUiStore.getState()
    expect(state.selectedRouteId).toBeNull()
    expect(state.visibleProfiles).toEqual(["nature", "mixed", "far"])
    expect(state.basemap).toBe("osm")
    expect(state.theme).toBe("system")
  })

  it("migrates legacy or unknown persisted basemap values to osm", async () => {
    localStorage.setItem(
      "garmin-routes-ui-v2",
      JSON.stringify({
        state: {
          theme: "dark",
          basemap: "openfreemap",
        },
        version: 0,
      }),
    )

    await useUiStore.persist.rehydrate()

    const state = useUiStore.getState()
    expect(state.basemap).toBe("osm")
    expect(state.theme).toBe("dark")
  })
})
