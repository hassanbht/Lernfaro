import assert from 'node:assert/strict'
import test from 'node:test'
import {
  attachmentExtension,
  canAddToLibrary,
  type PromotableAttachment,
} from '../lib/attachment-promotion'
import type { SupportedFormats } from '../lib/reading-api'

/**
 * Which chat attachments may become library materials.
 *
 * The answer is the reader's own format list — the same one the library's file
 * picker trusts — so these cases pin the boundary rather than a second, drifting
 * copy of it: a chat can carry an image the library cannot ingest, and offering
 * the action for it would promise something the server would reject.
 */

const formats: SupportedFormats = {
  extensions: ['.pdf', '.docx', '.md', '.epub'],
  max_bytes: 50 * 1024 * 1024,
  raw_view_extensions: ['.pdf'],
}

const pdf: PromotableAttachment = {
  filename: 'chapter 1.pdf',
  mimeType: 'application/pdf',
  base64: 'JVBERi0xLjQ=',
  size: 1024,
}

test('the extension is read the way a filename actually ends', () => {
  assert.equal(attachmentExtension('chapter.PDF'), '.pdf')
  assert.equal(attachmentExtension('notes.v2.docx'), '.docx')
  // A dotfile has no extension; a trailing dot names nothing either.
  assert.equal(attachmentExtension('.env'), '')
  assert.equal(attachmentExtension('README.'), '')
  assert.equal(attachmentExtension(''), '')
})

test('a document the reader opens can be added to the library', () => {
  assert.equal(canAddToLibrary(pdf, formats), true)
  assert.equal(canAddToLibrary({ ...pdf, size: undefined }, formats), true)
})

test('a chat-only file is not offered, but nothing about the chat changes', () => {
  assert.equal(
    canAddToLibrary({ ...pdf, filename: 'screenshot.png', mimeType: 'image/png' }, formats),
    false
  )
  assert.equal(canAddToLibrary({ ...pdf, filename: 'bookmark.html' }, formats), false)
})

test('oversized and empty files are not offered', () => {
  assert.equal(
    canAddToLibrary({ ...pdf, size: formats.max_bytes + 1 }, formats),
    false
  )
  assert.equal(canAddToLibrary({ ...pdf, size: formats.max_bytes }, formats), true)
  assert.equal(canAddToLibrary({ ...pdf, size: 0 }, formats), false)
})

test('without server formats or without bytes there is nothing to offer', () => {
  // Formats unknown (the request failed): stay silent instead of guessing.
  assert.equal(canAddToLibrary(pdf, null), false)
  // A restored reference may have no bytes left in the composer.
  assert.equal(canAddToLibrary({ filename: pdf.filename, size: 10 }, formats), false)
})
