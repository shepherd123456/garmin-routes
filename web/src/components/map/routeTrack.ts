import { distanceMeters } from "./kmMarkers"

/** A [lon, lat] line with the distance (m) of every vertex from its start. */
export interface RouteTrack {
  coordinates: number[][]
  along: number[]
  total: number
}

export interface TrackPlace {
  /** Share of the length: 0 is the start, 1 the end. */
  at: number
  lon: number
  lat: number
}

/** Where a route runs twice, two places this near (m) to the pointer count as equally near. */
const SAME_DISTANCE_M = 15
/** Places this near (m) along the route belong to one pass of it. */
const SAME_PASS_M = 100

export function buildTrack(coordinates: number[][]): RouteTrack | null {
  const along = [0]
  for (let i = 1; i < coordinates.length; i += 1) {
    along.push(
      along[i - 1] + distanceMeters(coordinates[i - 1], coordinates[i]),
    )
  }
  const total = along[along.length - 1]
  return coordinates.length >= 2 && total > 0
    ? { coordinates, along, total }
    : null
}

export function placeOnTrack(track: RouteTrack, at: number): TrackPlace {
  const share = Math.min(1, Math.max(0, at))
  const target = share * track.total
  let low = 1
  let high = track.along.length - 1
  while (low < high) {
    const middle = (low + high) >> 1
    if (track.along[middle] < target) low = middle + 1
    else high = middle
  }
  const from = track.coordinates[low - 1]
  const to = track.coordinates[low]
  const segment = track.along[low] - track.along[low - 1]
  const ratio = segment > 0 ? (target - track.along[low - 1]) / segment : 0
  return {
    at: share,
    lon: from[0] + (to[0] - from[0]) * ratio,
    lat: from[1] + (to[1] - from[1]) * ratio,
  }
}

/**
 * The place on the track nearest to a point. On a stretch run there and back two places are
 * equally near; the one closer (along the route) to `previous` wins, so the cursor does not jump.
 */
export function nearestOnTrack(
  track: RouteTrack,
  lon: number,
  lat: number,
  previous: number | null = null,
): TrackPlace {
  // Flat metres around the point are exact enough for picking the nearest segment.
  const kx = 111_320 * Math.cos((lat * Math.PI) / 180)
  const ky = 110_540
  const found: { distance: number; at: number }[] = []
  let best = Infinity
  for (let i = 1; i < track.coordinates.length; i += 1) {
    const ax = (track.coordinates[i - 1][0] - lon) * kx
    const ay = (track.coordinates[i - 1][1] - lat) * ky
    const dx = (track.coordinates[i][0] - lon) * kx - ax
    const dy = (track.coordinates[i][1] - lat) * ky - ay
    const span = dx * dx + dy * dy
    const t =
      span > 0 ? Math.min(1, Math.max(0, -(ax * dx + ay * dy) / span)) : 0
    const distance = Math.hypot(ax + t * dx, ay + t * dy)
    best = Math.min(best, distance)
    found.push({
      distance,
      at:
        (track.along[i - 1] + t * (track.along[i] - track.along[i - 1])) /
        track.total,
    })
  }
  const nearest = (places: typeof found) =>
    places.reduce((a, b) => (b.distance < a.distance ? b : a))
  if (previous === null) return placeOnTrack(track, nearest(found).at)
  const near = found.filter((place) => place.distance <= best + SAME_DISTANCE_M)
  const pass = near.reduce((a, b) =>
    Math.abs(b.at - previous) < Math.abs(a.at - previous) ? b : a,
  )
  const samePass = near.filter(
    (place) => Math.abs(place.at - pass.at) * track.total < SAME_PASS_M,
  )
  return placeOnTrack(track, nearest(samePass).at)
}

const KEY_STEP_KM = 0.1
const KEY_PAGE_KM = 1

/**
 * Where a key moves the cursor, as for any slider; Escape puts it away (null).
 * undefined: the key is not ours.
 */
export function cursorAfterKey(
  key: string,
  at: number | null,
  lengthKm: number,
): number | null | undefined {
  const moves: Record<string, number> = {
    ArrowRight: KEY_STEP_KM,
    ArrowUp: KEY_STEP_KM,
    ArrowLeft: -KEY_STEP_KM,
    ArrowDown: -KEY_STEP_KM,
    PageUp: KEY_PAGE_KM,
    PageDown: -KEY_PAGE_KM,
  }
  if (key === "Escape") return null
  if (key === "Home") return 0
  if (key === "End") return 1
  const move = moves[key]
  if (move === undefined || !(lengthKm > 0)) return undefined
  return Math.min(1, Math.max(0, (at ?? 0) + move / lengthKm))
}
