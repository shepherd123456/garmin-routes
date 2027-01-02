import { webKitVitest } from "web-kit/config/vitest.mjs"

export default webKitVitest({
  root: import.meta.dirname,
  // The test files replace the same modules (the map, the API) each in its own way. Without
  // isolation a module loaded by an earlier file stays and the replacement is silently ignored.
  test: { isolate: true },
})
