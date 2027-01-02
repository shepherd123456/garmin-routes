import { afterEach, describe, expect, it, vi } from "vitest"
import { jobEventsUrl, jobRoutesZipUrl, joinUrl, routeGpxUrl, uploadRun } from "./api"
import { copy } from "./copy"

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

describe("uploadRun", () => {
  const file = new File(["data"], "run.fit")
  const answer = (body: string, status: number) => {
    const fetchMock = vi.fn(async (_url: string, _init: RequestInit) => new Response(body, { status }))
    vi.stubGlobal("fetch", fetchMock)
    return fetchMock
  }

  afterEach(() => vi.unstubAllGlobals())

  it("posts the file as a form field and returns the answer", async () => {
    const fetchMock = answer(JSON.stringify({ run_id: "run1" }), 200)
    await expect(uploadRun(file)).resolves.toEqual({ run_id: "run1" })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe("/api/runs")
    expect(init.method).toBe("POST")
    expect(((init.body as FormData).get("file") as File).name).toBe("run.fit")
  })

  it("words every failure in Czech and keeps the server's body in detail", async () => {
    const refused = { detail: "Soubor je prázdný." }
    answer(JSON.stringify(refused), 400)
    await expect(uploadRun(file)).rejects.toMatchObject({
      status: 400,
      message: refused.detail,
      detail: refused,
    })

    answer(JSON.stringify({ detail: [{ msg: "Field required" }] }), 422)
    await expect(uploadRun(file)).rejects.toMatchObject({
      status: 422,
      message: copy.errors.invalidInput,
    })

    answer("<html>Bad gateway</html>", 502)
    await expect(uploadRun(file)).rejects.toMatchObject({
      status: 502,
      message: copy.errors.requestFailed,
    })
  })
})
