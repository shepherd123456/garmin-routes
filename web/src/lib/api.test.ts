import { describe, expect, it } from "vitest"
import { jobEventsUrl, jobRoutesZipUrl, joinUrl, routeGpxUrl } from "./api"

describe("joinUrl", () => {
  it("joins base and path with exactly one slash", () => {
    expect(joinUrl("", "/api/jobs/123")).toBe("/api/jobs/123")
    expect(joinUrl("", "//api/jobs/123")).toBe("/api/jobs/123")
    expect(joinUrl("/", "/api/jobs/123")).toBe("/api/jobs/123")
    expect(joinUrl("///", "///api/jobs/123")).toBe("/api/jobs/123")
    expect(joinUrl("http://localhost:8000", "/api/jobs/123")).toBe(
      "http://localhost:8000/api/jobs/123",
    )
    expect(joinUrl("http://localhost:8000/", "/api/jobs/123")).toBe(
      "http://localhost:8000/api/jobs/123",
    )
    expect(joinUrl("http://localhost:8000/", "api/jobs/123")).toBe(
      "http://localhost:8000/api/jobs/123",
    )
    expect(joinUrl("/sub/", "/api/jobs/123")).toBe("/sub/api/jobs/123")
  })

  it("builds single-slash SSE and download URLs", () => {
    expect(jobEventsUrl("abc")).toBe("/api/jobs/abc/events")
    expect(routeGpxUrl("abc-nature-1")).toBe("/api/routes/abc-nature-1.gpx")
    expect(jobRoutesZipUrl("abc")).toBe("/api/jobs/abc/routes.zip")
  })
})
