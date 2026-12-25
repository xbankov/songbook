import { ref } from 'vue'
import { apiDelete, apiUpload } from '../api/client'
import { confirmAction } from './useConfirmDialog'

function errorMessage(e: unknown, fallback: string): string {
  return e instanceof Error ? e.message : fallback
}

// Records a song's audio take in the browser, uploads it, and deletes it.
// The state lives outside the audio controls so that a recording keeps
// going while performance mode hides them.
export function useSongAudio(songId: () => string) {
  const hasAudio = ref(false)
  const recording = ref(false)
  const error = ref('')
  let mediaRecorder: MediaRecorder | null = null
  let chunks: Blob[] = []

  // Called when another song loads into the page.
  function reset(songHasAudio: boolean) {
    hasAudio.value = songHasAudio
  }

  async function upload() {
    const formData = new FormData()
    formData.append('file', new Blob(chunks, { type: 'audio/webm' }), 'recording.webm')
    error.value = ''
    try {
      await apiUpload(`/api/songs/${songId()}/audio`, formData)
      hasAudio.value = true
    } catch (e: unknown) {
      error.value = errorMessage(e, 'Upload failed')
    }
  }

  async function start() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      mediaRecorder = new MediaRecorder(stream)
      chunks = []
      mediaRecorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data)
      }
      mediaRecorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop())
        void upload()
      }
      mediaRecorder.start()
      recording.value = true
    } catch (e: unknown) {
      error.value = errorMessage(e, 'Recording failed')
    }
  }

  function stop() {
    if (mediaRecorder && mediaRecorder.state !== 'inactive') {
      mediaRecorder.stop()
      recording.value = false
    }
  }

  async function remove() {
    const id = songId()
    error.value = ''
    const deleted = await confirmAction({
      title: 'Delete the audio recording?',
      message: 'This cannot be undone. The song itself stays.',
      confirmLabel: 'Delete',
      danger: true,
      action: () => apiDelete(`/api/songs/${id}/audio`),
    })
    // Another song may have loaded while the recording was being deleted.
    if (deleted && songId() === id) hasAudio.value = false
  }

  return { hasAudio, recording, error, reset, start, stop, remove }
}
