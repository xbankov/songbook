<script setup lang="ts">
import { computed, ref } from 'vue'
import { apiGet } from '../api/client'

defineEmits<{
  import: [url: string]
}>()

interface SearchResult {
  title: string
  artist: string
  url: string
  source: string
  type: string
  type_label?: string | null
  rating: number
  votes: number
  version?: number | null
  version_count?: number | null
  version_description?: string | null
  key?: string | null
  difficulty?: string | null
  updated?: string | null
  verified?: boolean
}

const searchQuery = ref('')
const searchResults = ref<SearchResult[]>([])
const searchSort = ref<'best' | 'votes' | 'newest'>('best')
const searching = ref(false)

// The server returns the best-weighted order; the other two sorts are local.
const sortedSearchResults = computed(() => {
  const results = [...searchResults.value]
  if (searchSort.value === 'votes') {
    return results.sort((a, b) => b.votes - a.votes || b.rating - a.rating)
  }
  if (searchSort.value === 'newest') {
    return results.sort((a, b) => (b.updated ?? '').localeCompare(a.updated ?? ''))
  }
  return results
})

async function doSearchImport() {
  if (!searchQuery.value.trim()) return
  searching.value = true
  try {
    const data = await apiGet<{ results: SearchResult[] }>('/api/search', { q: searchQuery.value })
    searchResults.value = data.results
  } catch (e: unknown) {
    // An empty list is the visible result; the cause stays in the console.
    console.warn('Song search failed', e)
    searchResults.value = []
  } finally {
    searching.value = false
  }
}
</script>

<template>
  <div class="search-import">
    <div class="search-bar">
      <input
        v-model="searchQuery"
        placeholder="Search for songs to import..."
        class="search-input"
        @keyup.enter="doSearchImport"
      />
      <button @click="doSearchImport" class="btn-primary" :disabled="searching">
        {{ searching ? 'Searching...' : 'Search' }}
      </button>
      <select
        v-model="searchSort"
        class="search-input sort-select"
        aria-label="Sort search results"
      >
        <option value="best">Best</option>
        <option value="votes">Most votes</option>
        <option value="newest">Newest</option>
      </select>
    </div>
    <div v-if="searchResults.length" class="search-results">
      <div v-for="(r, index) in sortedSearchResults" :key="r.url" class="search-result">
        <div class="result-info">
          <div class="result-title">
            <strong>{{ r.title }}</strong> — {{ r.artist }}
            <span v-if="searchSort === 'best' && index === 0" class="badge badge-best">Best</span>
          </div>
          <div class="result-meta">
            <span class="badge">{{ r.type_label || r.type }}</span>
            <span v-if="r.version != null">
              v{{ r.version }}<template v-if="r.version_count"> of {{ r.version_count }}</template>
            </span>
            <span>{{ r.rating.toFixed(1) }}★ ({{ r.votes.toLocaleString() }} votes)</span>
            <span v-if="r.key">Key {{ r.key }}</span>
            <span v-if="r.difficulty">{{ r.difficulty }}</span>
            <span v-if="r.updated">updated {{ r.updated.slice(0, 4) }}</span>
            <span v-if="r.verified" class="verified">verified</span>
          </div>
        </div>
        <div class="result-actions">
          <a :href="r.url" target="_blank" rel="noopener noreferrer" class="source-link">
            Source: {{ r.source === 'ultimate-guitar' ? 'Ultimate Guitar' : r.source }}
          </a>
          <button @click="$emit('import', r.url)" class="btn-sm">Import</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.search-import {
  margin-bottom: 1rem;
}
.search-bar {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.search-results {
  max-height: 300px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--surface);
}
.search-result {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-size: 0.85rem;
}
.search-result:last-child {
  border-bottom: none;
}
.result-info {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  min-width: 0;
}
.result-title {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  flex-wrap: wrap;
}
.result-meta {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  flex-wrap: wrap;
  color: var(--text-muted);
  font-size: 0.78rem;
}
.result-actions {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  flex-shrink: 0;
}
.source-link {
  color: var(--accent);
  font-size: 0.75rem;
  text-decoration: none;
}
.source-link:hover {
  text-decoration: underline;
}
.search-input {
  flex: 1;
  min-width: 150px;
  padding: 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.9rem;
}
.search-input:focus {
  outline: none;
  border-color: var(--accent);
}
.btn-primary {
  padding: 0.5rem 1rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
}
.badge {
  font-size: 0.75rem;
  padding: 0.15rem 0.4rem;
  background: var(--hover);
  border-radius: 3px;
  color: var(--text-muted);
}
.badge-best {
  background: var(--accent);
  color: #000;
}
.verified {
  color: #2e8b57;
}
.sort-select {
  flex: 0 0 auto;
  min-width: 110px;
}
.btn-sm {
  padding: 0.25rem 0.5rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 3px;
  cursor: pointer;
  font-size: 0.8rem;
}
</style>
