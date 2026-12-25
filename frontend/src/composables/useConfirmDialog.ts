import { readonly, ref, shallowRef } from 'vue'

export interface ConfirmOptions {
  title: string
  // What happens on confirming, in one or two sentences.
  message?: string
  confirmLabel: string
  danger?: boolean
  // Runs on confirming, while the dialog stays open. A failure is shown in the
  // dialog, so the user can try again or cancel.
  action?: () => Promise<void>
  // A side action to take before deciding, such as saving a copy.
  extra?: { label: string; run: () => Promise<void> }
}

interface ConfirmRequest extends ConfirmOptions {
  resolve: (confirmed: boolean) => void
}

// One dialog serves the whole app, so its state is shared.
const request = shallowRef<ConfirmRequest | null>(null)
const busy = ref(false)
const error = ref('')

function close(confirmed: boolean) {
  const closing = request.value
  request.value = null
  error.value = ''
  closing?.resolve(confirmed)
}

/**
 * Ask the user to confirm an action in the app's own dialog.
 *
 * Resolves to true once the user confirmed and `action`, if any, succeeded,
 * and to false when the user cancelled.
 */
export function confirmAction(options: ConfirmOptions): Promise<boolean> {
  // A running action still needs the dialog to report its result.
  if (busy.value) return Promise.resolve(false)
  close(false)
  return new Promise((resolve) => {
    request.value = { ...options, resolve }
  })
}

async function run(step: () => Promise<void>): Promise<boolean> {
  busy.value = true
  error.value = ''
  try {
    await step()
    return true
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Something went wrong. Try again.'
    return false
  } finally {
    busy.value = false
  }
}

async function accept() {
  if (busy.value || !request.value) return
  const { action } = request.value
  if (!action || (await run(action))) close(true)
}

function cancel() {
  if (!busy.value) close(false)
}

async function runExtra() {
  const extra = request.value?.extra
  if (extra && !busy.value) await run(extra.run)
}

/** The dialog's state and buttons, for the component that shows it. */
export function useConfirmDialog() {
  return { request, busy: readonly(busy), error: readonly(error), accept, cancel, runExtra }
}
