<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { checkForUpdateOnce, type AvailableUpdate } from '../api/updates'

const update = ref<AvailableUpdate | null>(null)

onMounted(async () => {
  update.value = await checkForUpdateOnce()
})

function formatSize(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
</script>

<template>
  <div v-if="update" class="update-banner" role="status">
    <span>Version {{ update.version }} is available.</span>
    <div class="actions">
      <!-- The app opens links to other sites in the system browser, which
           downloads the APK and hands it to the Android installer. -->
      <a class="btn-primary" :href="update.apkUrl" target="_blank" rel="noopener">
        Download ({{ formatSize(update.apkSize) }})
      </a>
      <button type="button" class="btn-secondary" @click="update = null">Later</button>
    </div>
  </div>
</template>

<style scoped>
.update-banner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin: 0.75rem 0;
  padding: 0.6rem 0.8rem;
  border: 1px solid var(--accent);
  border-radius: 4px;
  background: var(--surface);
  color: var(--text);
  font-size: 0.9rem;
}
.actions {
  display: flex;
  gap: 0.5rem;
}
.btn-primary,
.btn-secondary {
  padding: 0.45rem 0.9rem;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-primary {
  background: var(--accent);
  color: #1a1a1a;
  border: 1px solid var(--accent);
  font-weight: 700;
  text-decoration: none;
}
.btn-secondary {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
}
@media print {
  .update-banner {
    display: none !important;
  }
}
</style>
