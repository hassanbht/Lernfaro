import { apiFetch } from '@/lib/api'
import type { MaterialDetail, SupportedFormats } from '@/lib/reading-api'
import { getSupportedFormats, uploadMaterial } from '@/lib/reading-api'

/**
 * Explicitly promoting a chat attachment into the private learning library.
 *
 * A chat attachment is a turn-scoped input: the composer holds its bytes, the
 * turn carries them, and nothing of it survives as a library material. That is
 * the contract the product owner chose, so promotion is a separate, deliberate
 * act — this module is the whole of it.
 *
 * Two things are deliberately *not* re-implemented here:
 *
 *  - which files the reader can ingest. `/api/reading/supported-formats` is the
 *    server's own answer (the file picker already trusts it), so a format the
 *    reader cannot open never offers the action;
 *  - ingestion itself. The material is created by the same `POST
 *    /api/reading/materials` the library's upload dialog uses, which means the
 *    same validation, the same content-addressed store, and the same ownership
 *    and permission checks. Content is hashed server-side, so a double click or
 *    an ordinary retry resolves to the one material rather than a second copy.
 */

export interface PromotableAttachment {
  filename: string
  mimeType?: string
  /** The composer's pending bytes. Without them there is nothing to promote. */
  base64?: string
  size?: number
}

/** The extension the reader would see, lowercased, including the dot. */
export function attachmentExtension(filename: string): string {
  const name = (filename || '').trim().toLowerCase()
  const dot = name.lastIndexOf('.')
  // `.env` is a name, `README.` is a name with a stray dot; neither has an
  // extension, and neither should be measured against the reader's list.
  return dot > 0 && dot < name.length - 1 ? name.slice(dot) : ''
}

/** Whether the reader's own format list contains this file's extension. */
export function readerExtensionSupported(
  filename: string,
  formats: SupportedFormats | null
): boolean {
  const extension = attachmentExtension(filename)
  if (!extension || !formats) return false
  return formats.extensions.some((value) => value.toLowerCase() === extension)
}

/**
 * Whether the reader can ingest this attachment, per the server's own list.
 *
 * `null` formats mean the list could not be loaded; the action stays hidden
 * rather than offering an upload the server would reject.
 */
export function canAddToLibrary(
  attachment: PromotableAttachment,
  formats: SupportedFormats | null
): boolean {
  if (!attachment.base64) return false
  if (!readerExtensionSupported(attachment.filename, formats)) return false
  if (attachment.size === undefined) return true
  return attachment.size > 0 && attachment.size <= (formats?.max_bytes ?? 0)
}

/**
 * Whether a *persisted* attachment can be promoted.
 *
 * Same question as :func:`canAddToLibrary`, minus the bytes: a stored
 * attachment is reachable by URL instead of held in the composer, so the URL —
 * not the base64 — is what must exist.
 */
export function canPromoteStoredAttachment(
  attachment: { url?: string; filename: string; size?: number },
  formats: SupportedFormats | null
): boolean {
  if (!attachment.url) return false
  if (!readerExtensionSupported(attachment.filename, formats)) return false
  if (attachment.size === undefined) return true
  return attachment.size > 0 && attachment.size <= (formats?.max_bytes ?? 0)
}

let formatsRequest: Promise<SupportedFormats | null> | null = null

/** The cached format list; one request per page load, failures cached as null. */
export function loadSupportedFormats(): Promise<SupportedFormats | null> {
  formatsRequest ??= getSupportedFormats().then(
    (formats) => formats,
    () => null
  )
  return formatsRequest
}

/** Test-only: forget the cached list so a case can choose its own answer. */
export function resetSupportedFormatsCache(): void {
  formatsRequest = null
}

/** The composer's base64 payload as the bytes it stands for. */
function base64Bytes(base64: string): ArrayBuffer {
  const binary = atob(base64)
  const buffer = new ArrayBuffer(binary.length)
  const bytes = new Uint8Array(buffer)
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index)
  }
  return buffer
}

/**
 * An attachment whose stored bytes the browser could not obtain.
 *
 * Separate from a failed ingestion because the sentences differ: nothing was
 * processed, so "the library could not prepare this file" would be a lie. The
 * caller owns the wording (it is translated there).
 */
export class AttachmentSourceUnavailableError extends Error {
  constructor() {
    super('the stored attachment could not be read')
    this.name = 'AttachmentSourceUnavailableError'
  }
}

/**
 * Create (or re-find) the library material for a *stored* attachment.
 *
 * The persisted-attachment list no longer holds bytes — only the URL the server
 * gave the message. That URL is fetched through the same authorized client as
 * the preview drawer, so the server decides who may read the file; nothing in
 * the request is taken from the browser's idea of where the file lives. The
 * upload that follows is the ordinary one, so identical bytes still resolve to
 * the material that already holds them.
 */
export async function promoteStoredAttachment(
  attachment: PromotableAttachment & { url?: string }
): Promise<MaterialDetail> {
  if (!attachment.url) throw new AttachmentSourceUnavailableError()
  const response = await apiFetch(attachment.url, { cache: 'no-store' })
  if (!response.ok) throw new AttachmentSourceUnavailableError()
  const blob = await response.blob()
  const file = new File([blob], attachment.filename, {
    type: attachment.mimeType || blob.type || 'application/octet-stream',
  })
  return uploadMaterial(file)
}

/**
 * Create (or re-find) the library material for this attachment.
 *
 * The file is rebuilt from the composer's bytes, so the reader receives the
 * exact document the learner attached — no re-encoding, no URL fetch, and no
 * client-supplied path involved.
 */
export async function addAttachmentToLibrary(
  attachment: PromotableAttachment
): Promise<MaterialDetail> {
  if (!attachment.base64) {
    throw new Error('This attachment is no longer available to add to the library.')
  }
  const file = new File([base64Bytes(attachment.base64)], attachment.filename, {
    type: attachment.mimeType || 'application/octet-stream',
  })
  // `reuse` defaults to true on the server: identical bytes resolve to the
  // material that already holds them, so a retry cannot fork a second copy.
  return uploadMaterial(file)
}
