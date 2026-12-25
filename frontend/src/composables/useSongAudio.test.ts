import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { apiDelete, apiUpload } from '../api/client'
import { useConfirmDialog } from './useConfirmDialog'
import { useSongAudio } from './useSongAudio'

vi.mock('../api/client', () => ({
  apiUpload: vi.fn(),
  apiDelete: vi.fn(),
}))

// A recorder that yields one chunk on stop, so no microphone is needed.
class FakeRecorder {
  state = 'inactive'
  ondataavailable: ((event: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  start() {
    this.state = 'recording'
  }
  stop() {
    this.state = 'inactive'
    this.ondataavailable?.({ data: new Blob(['audio'], { type: 'audio/webm' }) })
    this.onstop?.()
  }
}

const stopTrack = vi.fn()
const getUserMedia = vi.fn()
const dialog = useConfirmDialog()

async function settle() {
  for (let i = 0; i < 5; i++) await Promise.resolve()
}

beforeEach(() => {
  getUserMedia.mockResolvedValue({ getTracks: () => [{ stop: stopTrack }] })
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
  vi.stubGlobal('MediaRecorder', FakeRecorder)
})

afterEach(() => {
  dialog.cancel()
  vi.unstubAllGlobals()
  vi.resetAllMocks()
})

describe('useSongAudio', () => {
  it('records, uploads the take to the current song and shows the player', async () => {
    vi.mocked(apiUpload).mockResolvedValue({})
    const audio = useSongAudio(() => 'a')

    await audio.start()
    expect(audio.recording.value).toBe(true)
    audio.stop()
    await settle()

    expect(audio.recording.value).toBe(false)
    expect(stopTrack).toHaveBeenCalled()
    expect(apiUpload).toHaveBeenCalledWith('/api/songs/a/audio', expect.any(FormData))
    const form = vi.mocked(apiUpload).mock.calls[0][1] as FormData
    expect((form.get('file') as File).name).toBe('recording.webm')
    expect(audio.hasAudio.value).toBe(true)
  })

  it('shows the server message when the upload fails', async () => {
    vi.mocked(apiUpload).mockRejectedValue(new Error('That file is too large.'))
    const audio = useSongAudio(() => 'a')

    await audio.start()
    audio.stop()
    await settle()

    expect(audio.error.value).toBe('That file is too large.')
    expect(audio.hasAudio.value).toBe(false)
  })

  it('reports a refused microphone', async () => {
    getUserMedia.mockRejectedValue(new Error('Permission denied'))
    const audio = useSongAudio(() => 'a')

    await audio.start()
    expect(audio.recording.value).toBe(false)
    expect(audio.error.value).toBe('Permission denied')
  })

  it('ignores stop when nothing is recording', () => {
    const audio = useSongAudio(() => 'a')
    audio.stop()
    expect(audio.recording.value).toBe(false)
  })

  it('deletes the take only after confirmation', async () => {
    vi.mocked(apiDelete).mockResolvedValue(undefined)
    const songId = ref('a')
    const audio = useSongAudio(() => songId.value)
    audio.reset(true)

    const cancelled = audio.remove()
    dialog.cancel()
    await cancelled
    expect(apiDelete).not.toHaveBeenCalled()
    expect(audio.hasAudio.value).toBe(true)

    const confirmed = audio.remove()
    await dialog.accept()
    await confirmed
    expect(apiDelete).toHaveBeenCalledWith('/api/songs/a/audio')
    expect(audio.hasAudio.value).toBe(false)
  })

  it('keeps the player when the delete fails', async () => {
    vi.mocked(apiDelete).mockRejectedValue(new Error('Server down'))
    const audio = useSongAudio(() => 'a')
    audio.reset(true)

    const removing = audio.remove()
    await dialog.accept()
    expect(dialog.error.value).toBe('Server down')
    dialog.cancel()
    await removing
    expect(audio.hasAudio.value).toBe(true)
  })

  it('keeps the player of a song opened while the delete was running', async () => {
    let finish: (value: unknown) => void = () => {}
    vi.mocked(apiDelete).mockReturnValue(new Promise((resolve) => (finish = resolve)))
    const songId = ref('a')
    const audio = useSongAudio(() => songId.value)
    audio.reset(true)

    const removing = audio.remove()
    const accepting = dialog.accept()
    songId.value = 'b'
    finish(undefined)
    await accepting
    await removing
    expect(audio.hasAudio.value).toBe(true)
  })
})
