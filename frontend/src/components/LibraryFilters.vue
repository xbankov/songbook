<script setup lang="ts">
import type { LibraryQuery } from '../composables/useLibraryQuery'

const props = defineProps<{ query: LibraryQuery }>()

// The refs are edited in place: the query object is shared with the page,
// which owns the request that applies the filters.
const { search, artist, difficulty, genre, hasFilters, applyFilters, clearFilters } = props.query
</script>

<template>
  <!-- No wrapper element: the fields sit in the page's toolbar row. -->
  <input
    v-model="search"
    placeholder="Search songs..."
    @input="applyFilters"
    class="search-input"
  />
  <input
    v-model="artist"
    placeholder="Filter by artist..."
    @input="applyFilters"
    class="search-input"
  />
  <select v-model="difficulty" @change="applyFilters" class="search-input filter-select">
    <option value="">All difficulties</option>
    <option value="easy">Easy</option>
    <option value="medium">Medium</option>
    <option value="hard">Hard</option>
  </select>
  <input v-model="genre" placeholder="Genre" @input="applyFilters" class="search-input" />
  <button v-if="hasFilters" @click="clearFilters" class="btn-secondary">Clear</button>
</template>

<style scoped>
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
.filter-select {
  flex: 0 0 auto;
  min-width: 140px;
}
.btn-secondary {
  padding: 0.5rem 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
}
.btn-secondary:hover {
  border-color: var(--accent);
}
</style>
