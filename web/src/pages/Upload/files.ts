export const ACCEPTED_EXTENSIONS = [".zip", ".fit", ".gz", ".gpx", ".tcx"] as const

export function hasAcceptedExtension(filename: string): boolean {
  const lower = filename.toLowerCase()
  return ACCEPTED_EXTENSIONS.some((extension) => lower.endsWith(extension))
}

/** A file size in plain Czech units, e.g. "850 kB" or "1,4 MB". */
export function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} kB`
  const megabytes = bytes / (1024 * 1024)
  return `${megabytes.toLocaleString("cs-CZ", { maximumFractionDigits: 1 })} MB`
}
