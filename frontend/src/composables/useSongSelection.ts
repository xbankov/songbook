import { computed, ref } from 'vue'

// The songs ticked in the song list. Ids stay selected when the list moves
// to another page, so a selection can span pages.
export function useSongSelection(visibleIds: () => string[]) {
  const selected = ref<Set<string>>(new Set())
  const selectedIds = computed(() => Array.from(selected.value))
  const allSelected = computed(() => {
    const ids = visibleIds()
    return ids.length > 0 && ids.every((id) => selected.value.has(id))
  })

  // Each change builds a new set, because Vue does not track edits inside one.
  function update(change: (next: Set<string>) => void) {
    const next = new Set(selected.value)
    change(next)
    selected.value = next
  }

  function toggle(id: string) {
    update((next) => (next.has(id) ? next.delete(id) : next.add(id)))
  }

  function deselect(id: string) {
    update((next) => next.delete(id))
  }

  // Selects or clears the visible songs only; other pages keep their state.
  function toggleAll() {
    const clear = allSelected.value
    update((next) => visibleIds().forEach((id) => (clear ? next.delete(id) : next.add(id))))
  }

  return { selected, selectedIds, allSelected, toggle, deselect, toggleAll }
}
