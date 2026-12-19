import { ApiError } from "./api"
import { copy } from "./copy"

export type FriendlyErrorKind =
  | "network"
  | "tooLarge"
  | "emptyFile"
  | "badFile"
  | "badType"
  | "notFound"
  | "publicMode"
  | "invalid"
  | "conflict"
  | "server"
  | "analysis"
  | "unknown"

/** A failure told in plain words: what happened, what to do, and the two ways on. */
export interface FriendlyError {
  kind: FriendlyErrorKind
  /** What happened. */
  title: string
  /** What to do next. */
  action: string
  /** Extra "Co teď?" tips; empty for most failures. */
  hints: readonly string[]
  retryLabel: string
  guideLabel: string
  guideHref: string
}

export interface FriendlyErrorOptions {
  /** A more specific text for 404, e.g. on the run page. */
  notFound?: string
}

const GUIDE_HREF = "/?navod=1"
const EMPTY_FILE_DETAIL = "Soubor je prázdný."

function card(
  kind: FriendlyErrorKind,
  text: { title: string; action: string },
  overrides: { title?: string | null; hints?: readonly string[] } = {},
): FriendlyError {
  return {
    kind,
    title: overrides.title || text.title,
    action: text.action,
    hints: overrides.hints ?? [],
    retryLabel: copy.errors.retry,
    guideLabel: copy.errors.openGuide,
    guideHref: GUIDE_HREF,
  }
}

/**
 * A server message that can be shown as it is: a short sentence, not JSON, not an
 * internal English validation text such as "Invalid run_id".
 */
export function presentableText(value: unknown): string | null {
  if (typeof value !== "string") return null
  const text = value.trim()
  if (!text || text.length > 300) return null
  if (/[{}[\]<>]/.test(text) || /^invalid\b/i.test(text) || /undefined|null/i.test(text)) {
    return null
  }
  return text
}

function serverDetail(error: ApiError): string | null {
  const payload = error.detail
  if (typeof payload === "object" && payload !== null && "detail" in payload) {
    return presentableText((payload as { detail?: unknown }).detail)
  }
  return null
}

function isNetworkFailure(error: unknown): boolean {
  // fetch rejects with a TypeError when the server cannot be reached at all.
  return error instanceof TypeError || (error instanceof ApiError && error.status === 0)
}

/** Map any failure of the upload and run endpoints to a friendly card. */
export function friendlyError(error: unknown, options: FriendlyErrorOptions = {}): FriendlyError {
  const texts = copy.errors
  if (isNetworkFailure(error)) return card("network", texts.network)
  if (!(error instanceof ApiError)) return card("unknown", texts.unknown)

  const detail = serverDetail(error)
  const status = error.status
  if (status === 413) return card("tooLarge", texts.tooLarge)
  if (status === 400) {
    if (detail === EMPTY_FILE_DETAIL) return card("emptyFile", texts.emptyFile)
    if (detail) return card("badFile", texts.badFile, { title: detail })
    return card("invalid", texts.invalid)
  }
  if (status === 403) return card("publicMode", texts.publicMode)
  if (status === 404) {
    return card("notFound", texts.notFound, { title: options.notFound ?? detail })
  }
  if (status === 409) return card("conflict", texts.conflict, { title: detail })
  if (status === 422) return card("invalid", texts.invalid)
  if (status >= 500) return card("server", texts.server)
  return card("unknown", texts.unknown)
}

/** A failed analysis: the server's Czech message as it is, plus what to try next. */
export function friendlyAnalysisError(message: string | null | undefined): FriendlyError {
  const analysis = copy.errors.analysis
  return card("analysis", analysis, {
    title: presentableText(message),
    hints: analysis.hints,
  })
}

/** A file the drop zone refuses before sending it anywhere. */
export function fileTypeError(): FriendlyError {
  return card("badType", copy.errors.badType)
}
