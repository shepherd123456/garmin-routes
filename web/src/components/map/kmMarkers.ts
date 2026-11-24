export interface KmMarker {
  km: number
  lon: number
  lat: number
}

const EARTH_RADIUS_M = 6_371_008.8
const END_GAP_M = 150

function toRadians(degrees: number): number {
  return (degrees * Math.PI) / 180
}

function distanceMeters(a: number[], b: number[]): number {
  const dLat = toRadians(b[1] - a[1])
  const dLon = toRadians(b[0] - a[0])
  const lat1 = toRadians(a[1])
  const lat2 = toRadians(b[1])
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)))
}

/**
 * Returns a marker for every full kilometre along a [lon, lat] line.
 * A marker closer than 150 m to the end is dropped, because a loop ends
 * at the start where the Start marker already is.
 */
export function computeKmMarkers(coordinates: number[][]): KmMarker[] {
  const found: { marker: KmMarker; distanceM: number }[] = []
  let travelled = 0
  let nextTarget = 1000

  for (let i = 1; i < coordinates.length; i += 1) {
    const previous = coordinates[i - 1]
    const current = coordinates[i]
    if (!previous || !current || previous.length < 2 || current.length < 2) continue

    const segment = distanceMeters(previous, current)
    while (segment > 0 && travelled + segment >= nextTarget) {
      const ratio = (nextTarget - travelled) / segment
      found.push({
        distanceM: nextTarget,
        marker: {
          km: found.length + 1,
          lon: previous[0] + (current[0] - previous[0]) * ratio,
          lat: previous[1] + (current[1] - previous[1]) * ratio,
        },
      })
      nextTarget += 1000
    }
    travelled += segment
  }

  return found
    .filter((item) => travelled - item.distanceM > END_GAP_M)
    .map((item) => item.marker)
}
