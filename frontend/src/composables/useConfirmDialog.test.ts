import { afterEach, describe, expect, it, vi } from 'vitest'
import { confirmAction, useConfirmDialog } from './useConfirmDialog'

const dialog = useConfirmDialog()
const question = { title: 'Delete it?', confirmLabel: 'Delete' }

afterEach(() => dialog.cancel())

describe('useConfirmDialog', () => {
  it('answers true on confirm and false on cancel', async () => {
    const confirmed = confirmAction(question)
    expect(dialog.request.value?.title).toBe('Delete it?')
    await dialog.accept()
    expect(await confirmed).toBe(true)
    expect(dialog.request.value).toBeNull()

    const cancelled = confirmAction(question)
    dialog.cancel()
    expect(await cancelled).toBe(false)
  })

  it('stays open and cannot be cancelled while the action runs', async () => {
    let finish = () => {}
    const action = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)))
    const confirmed = confirmAction({ ...question, action })

    const accepting = dialog.accept()
    expect(dialog.busy.value).toBe(true)
    dialog.cancel()
    await dialog.accept()
    expect(await confirmAction(question)).toBe(false)
    expect(dialog.request.value).not.toBeNull()
    expect(action).toHaveBeenCalledTimes(1)

    finish()
    await accepting
    expect(await confirmed).toBe(true)
    expect(dialog.busy.value).toBe(false)
  })

  it('shows a failed action and lets the user try again', async () => {
    const action = vi
      .fn<() => Promise<void>>()
      .mockRejectedValueOnce(new Error('Server down'))
      .mockResolvedValue()
    const confirmed = confirmAction({ ...question, action })

    await dialog.accept()
    expect(dialog.error.value).toBe('Server down')
    expect(dialog.request.value).not.toBeNull()

    await dialog.accept()
    expect(await confirmed).toBe(true)
    expect(dialog.error.value).toBe('')
  })

  it('keeps the question open after the side action, also when that fails', async () => {
    const run = vi.fn<() => Promise<void>>().mockResolvedValueOnce().mockRejectedValue('offline')
    const confirmed = confirmAction({ ...question, extra: { label: 'Export first', run } })

    await dialog.runExtra()
    expect(dialog.error.value).toBe('')
    await dialog.runExtra()
    expect(dialog.error.value).toBe('Something went wrong. Try again.')
    expect(dialog.request.value).not.toBeNull()

    dialog.cancel()
    expect(await confirmed).toBe(false)
  })

  it('answers false to a question that a newer one replaces', async () => {
    const first = confirmAction(question)
    const second = confirmAction({ ...question, title: 'Restore it?' })
    expect(await first).toBe(false)
    await dialog.accept()
    expect(await second).toBe(true)
  })
})
