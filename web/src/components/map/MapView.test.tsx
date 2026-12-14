import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { MapView } from "./MapView"
import type { MapProviderProps } from "./types"

describe("MapView", () => {
  it("tells the map when it is only a small preview", () => {
    const seen: MapProviderProps[] = []
    const FakeProvider = (props: MapProviderProps) => {
      seen.push(props)
      return null
    }
    const client = new QueryClient()
    render(
      <QueryClientProvider client={client}>
        <MapView provider={FakeProvider} thumbnail showBasemapSwitcher={false} />
        <MapView provider={FakeProvider} showBasemapSwitcher={false} />
      </QueryClientProvider>,
    )
    expect(seen.map((props) => props.thumbnail)).toEqual([true, false])
  })
})
