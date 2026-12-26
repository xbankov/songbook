<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useConfirmDialog } from '../composables/useConfirmDialog'
import AppNotice from './AppNotice.vue'

const { request, busy, error, accept, cancel, runExtra } = useConfirmDialog()
const route = useRoute()
const dialog = ref<HTMLDialogElement | null>(null)

// A modal <dialog> traps focus, makes the page behind it inert and gives
// focus back to the control that opened it.
watch(
  request,
  (current) => {
    if (current && !dialog.value?.open) dialog.value?.showModal()
    if (!current) dialog.value?.close()
  },
  { flush: 'post' },
)

// The question is about the page it was asked on.
watch(() => route.fullPath, cancel)

function onKeydown(event: KeyboardEvent) {
  // Page shortcuts, such as those of performance mode, must not run behind it.
  event.stopPropagation()
  // The browser closes the dialog on a second Escape even if `cancel` is prevented.
  if (event.key === 'Escape' && busy.value) event.preventDefault()
}
</script>

<template>
  <dialog
    ref="dialog"
    class="confirm-dialog"
    aria-labelledby="confirm-title"
    :aria-describedby="request?.message ? 'confirm-message' : undefined"
    @cancel.prevent="cancel"
    @click.self="cancel"
    @pointerdown.stop
    @keydown="onKeydown"
  >
    <div v-if="request" class="confirm-body">
      <h2 id="confirm-title">{{ request.title }}</h2>
      <p v-if="request.message" id="confirm-message">{{ request.message }}</p>
      <button
        v-if="request.extra"
        type="button"
        class="confirm-extra"
        :disabled="busy"
        @click="runExtra"
      >
        {{ request.extra.label }}
      </button>
      <AppNotice v-if="error" type="error" :message="error" />
      <div class="confirm-actions">
        <button type="button" class="confirm-button" autofocus :disabled="busy" @click="cancel">
          Cancel
        </button>
        <button
          type="button"
          class="confirm-button"
          :class="request.danger ? 'danger' : 'primary'"
          :disabled="busy"
          @click="accept"
        >
          {{ busy ? 'Working…' : request.confirmLabel }}
        </button>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.confirm-dialog {
  width: min(26rem, calc(100vw - 2rem));
  padding: 0;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text);
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.4);
}
.confirm-dialog::backdrop {
  background: rgba(0, 0, 0, 0.6);
}
.confirm-body {
  padding: 1.25rem;
}
.confirm-body h2 {
  margin: 0;
  font-size: 1.1rem;
  overflow-wrap: anywhere;
}
.confirm-body p {
  margin: 0.5rem 0 0;
  color: var(--text-muted);
  font-size: 0.9rem;
  overflow-wrap: anywhere;
}
.confirm-extra {
  min-height: 44px;
  padding: 0;
  background: none;
  border: none;
  color: var(--text-muted);
  font-size: 0.85rem;
  text-decoration: underline;
  cursor: pointer;
}
.confirm-extra:hover {
  color: var(--text);
}
.confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.5rem;
  margin-top: 1rem;
}
.confirm-button {
  min-height: 44px;
  padding: 0.4rem 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.9rem;
  cursor: pointer;
}
.confirm-button:hover {
  border-color: var(--accent);
}
.confirm-button.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: #000;
}
.confirm-button.danger {
  background: #c0392b;
  border-color: #c0392b;
  color: #fff;
}
.confirm-button.danger:hover {
  background: #a93226;
}
.confirm-dialog button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.confirm-dialog button:disabled {
  opacity: 0.6;
  cursor: default;
}
</style>

<style>
/* The page behind an open dialog must not scroll. */
html:has(.confirm-dialog[open]) {
  overflow: hidden;
}
</style>
