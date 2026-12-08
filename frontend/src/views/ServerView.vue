<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { checkServer, getServerUrl, normalizeServerUrl, setServerUrl } from '../api/server'

const router = useRouter()
const auth = useAuthStore()

const current = getServerUrl()
const address = ref(current ?? '')
const error = ref('')
const checking = ref(false)

async function submit() {
  error.value = ''
  checking.value = true
  try {
    const origin = normalizeServerUrl(address.value)
    await checkServer(origin)
    setServerUrl(origin)
    // A sign-in belongs to one server, so a new server needs a new sign-in.
    if (origin !== current && auth.isAuthenticated) {
      await auth.logout()
    }
    await router.push('/songs')
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not use that server.'
  } finally {
    checking.value = false
  }
}
</script>

<template>
  <div class="server-page">
    <div class="server-card">
      <h1>Songbook</h1>
      <p class="subtitle">Enter the address of your Songbook server.</p>
      <form @submit.prevent="submit">
        <div class="field">
          <label for="server-url">Server endpoint URL</label>
          <!-- Plain text rather than type="url", so https:// may be left out. -->
          <input
            id="server-url"
            v-model="address"
            type="text"
            inputmode="url"
            autocapitalize="off"
            autocomplete="url"
            placeholder="https://songbook.example.com"
            required
            autofocus
          />
        </div>
        <div v-if="error" class="error" role="alert">{{ error }}</div>
        <button type="submit" class="btn-primary" :disabled="checking">
          {{ checking ? 'Checking…' : 'Connect' }}
        </button>
        <router-link v-if="current" to="/settings" class="cancel">Cancel</router-link>
      </form>
    </div>
  </div>
</template>

<style scoped>
.server-page {
  display: flex;
  justify-content: center;
  padding-top: 6rem;
}
.server-card {
  width: 100%;
  max-width: 360px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 2rem;
}
h1 {
  margin: 0 0 0.25rem;
  font-size: 1.5rem;
  text-align: center;
}
.subtitle {
  text-align: center;
  color: var(--text-muted);
  font-size: 0.85rem;
  margin: 0 0 1.5rem;
}
.field {
  margin-bottom: 1rem;
}
.field label {
  display: block;
  font-size: 0.85rem;
  margin-bottom: 0.25rem;
  color: var(--text-muted);
}
.field input {
  width: 100%;
  padding: 0.6rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.95rem;
  box-sizing: border-box;
}
.field input:focus {
  outline: none;
  border-color: var(--accent);
}
.error {
  color: #e74c3c;
  font-size: 0.85rem;
  margin-bottom: 0.75rem;
}
.btn-primary {
  width: 100%;
  padding: 0.6rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.95rem;
  font-weight: 600;
}
.btn-primary:hover {
  opacity: 0.9;
}
.btn-primary:disabled {
  opacity: 0.6;
  cursor: default;
}
.cancel {
  display: block;
  margin-top: 0.75rem;
  text-align: center;
  font-size: 0.85rem;
}
</style>
