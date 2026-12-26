<script setup lang="ts">
// `label` names the item too, so screen readers can tell the buttons apart.
defineProps<{ label: string }>()
</script>

<template>
  <button type="button" class="delete-button" :aria-label="label" :title="label">
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <path
        d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </svg>
  </button>
</template>

<style scoped>
.delete-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  min-height: 44px;
  padding: 0;
  background: none;
  border: 1px solid transparent;
  border-radius: 4px;
  color: var(--danger);
  cursor: pointer;
}
.delete-button:hover {
  border-color: var(--danger);
}
.delete-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
