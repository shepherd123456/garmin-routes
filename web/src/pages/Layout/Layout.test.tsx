import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router"
import { beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { useUiStore } from "@/stores/ui"
import Layout from "./index"

function renderLayout() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<div>Generate Home</div>} />
            <Route path="data" element={<div>Data View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("Layout", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.spyOn(api, "fetchHealth").mockResolvedValue({
      status: "ok",
      public: false,
      llm: false,
      ai_review: false,
    })
    localStorage.clear()
    document.documentElement.classList.remove("dark")
    useUiStore.setState(useUiStore.getInitialState(), true)
  })

  it("renders navigation links and toggles dark mode", async () => {
    const user = userEvent.setup()
    renderLayout()

    expect(screen.getByText("garmin-routes")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /generovat/i })).toHaveAttribute("href", "/")
    expect(screen.getByRole("link", { name: /moje trasy/i })).toHaveAttribute("href", "/routes")
    expect(screen.getByRole("link", { name: /nahrát běh/i })).toHaveAttribute("href", "/upload")
    expect(screen.getByRole("link", { name: /co se naučilo/i })).toHaveAttribute("href", "/learned")
    expect(screen.getByRole("link", { name: /mapová data/i })).toHaveAttribute("href", "/data")
    // The guide: a round "?" in the header and a footer link, both to /guide.
    const guideLinks = await screen.findAllByRole("link", { name: "Jak to funguje" })
    expect(guideLinks).toHaveLength(2)
    for (const link of guideLinks) expect(link).toHaveAttribute("href", "/guide")
    expect(guideLinks[0]).toHaveTextContent("?")
    expect(screen.getByText("Generate Home")).toBeInTheDocument()

    const toggle = screen.getByRole("button", { name: /přepnout na tmavý režim/i })
    await user.click(toggle)

    expect(useUiStore.getState().theme).toBe("dark")
    expect(document.documentElement.classList.contains("dark")).toBe(true)
    expect(screen.getByRole("button", { name: /přepnout na světlý režim/i })).toBeInTheDocument()
  })

  it("hides the personal pages in public mode", async () => {
    vi.spyOn(api, "fetchHealth").mockResolvedValue({
      status: "ok",
      public: true,
      llm: false,
      ai_review: false,
    })
    renderLayout()
    await waitFor(() =>
      expect(screen.queryByRole("link", { name: /moje trasy/i })).not.toBeInTheDocument(),
    )
    expect(screen.queryByRole("link", { name: /nahrát běh/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /co se naučilo/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: "Jak to funguje" })).not.toBeInTheDocument()
    expect(screen.getByRole("link", { name: /generovat/i })).toBeInTheDocument()
  })
})
