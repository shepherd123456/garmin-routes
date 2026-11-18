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
    expect(initial.basemap).toBe("openfreemap")
    expect(initial.theme).toBe("system")

    initial.setSelectedRouteId("job1-nature-1")
    initial.toggleProfile("mixed")
    initial.setBasemap("opentopomap")
    initial.setTheme("dark")

    const updated = useUiStore.getState()
    expect(updated.selectedRouteId).toBe("job1-nature-1")
    expect(updated.visibleProfiles).toEqual(["nature", "far"])
    expect(updated.basemap).toBe("opentopomap")
    expect(updated.theme).toBe("dark")

    const persistedRaw = localStorage.getItem("garmin-routes-ui")
    expect(persistedRaw).not.toBeNull()
    const persisted = JSON.parse(persistedRaw!) as { state: Record<string, unknown> }
    expect(persisted.state).toEqual({
      theme: "dark",
      basemap: "opentopomap",
    })
  })

  it("resets cleanly between tests", () => {
    const state = useUiStore.getState()
    expect(state.selectedRouteId).toBeNull()
    expect(state.visibleProfiles).toEqual(["nature", "mixed", "far"])
    expect(state.basemap).toBe("openfreemap")
    expect(state.theme).toBe("system")
  })
})
