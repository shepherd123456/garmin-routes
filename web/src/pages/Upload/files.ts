export const ACCEPTED_EXTENSIONS = [".zip", ".fit", ".gz", ".gpx", ".tcx"] as const

export function hasAcceptedExtension(filename: string): boolean {
  const lower = filename.toLowerCase()
  return ACCEPTED_EXTENSIONS.some((extension) => lower.endsWith(extension))
}
