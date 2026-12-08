import { useDebounceFn } from '@vueuse/core'
import { computed, ref } from 'vue'
import { useSongStore } from '../stores/songs'

export const LIBRARY_PAGE_SIZE = 25
const SEARCH_DELAY_MS = 300

// The page numbers shown in the pager: up to five, starting two before the
// current page where possible.
export function pageWindow(page: number, totalPages: number): number[] {
  const start = Math.max(1, page - 2)
  const end = Math.min(totalPages, start + 4)
  return Array.from({ length: end - start + 1 }, (_, i) => start + i)
}

// The song library's filters, sort order and page, and the request that loads
// the matching page of songs into the song store.
export function useLibraryQuery() {
  const store = useSongStore()
  const search = ref('')
  const artist = ref('')
  const difficulty = ref('')
  const genre = ref('')
  const letter = ref('')
  const page = ref(1)
  const sortBy = ref('updated_at')
  const sortOrder = ref('desc')

  const totalPages = computed(() => Math.max(1, Math.ceil(store.total / LIBRARY_PAGE_SIZE)))
  const pageNumbers = computed(() => pageWindow(page.value, totalPages.value))
  const hasFilters = computed(
    () => !!(search.value || artist.value || difficulty.value || genre.value || letter.value),
  )

  function listParams() {
    return {
      search: search.value || undefined,
      artist: artist.value || undefined,
      difficulty: difficulty.value || undefined,
      genre: genre.value || undefined,
      letter: letter.value || undefined,
      sort: sortBy.value,
      order: sortOrder.value,
      limit: LIBRARY_PAGE_SIZE,
      offset: (page.value - 1) * LIBRARY_PAGE_SIZE,
    }
  }

  async function fetchPage() {
    await store.fetchSongs(listParams())
    // The library can shrink between requests, which leaves the page empty.
    if (page.value > totalPages.value) {
      page.value = totalPages.value
      await store.fetchSongs(listParams())
    }
  }

  async function showFirstPage() {
    page.value = 1
    await fetchPage()
  }

  // Waits until typing pauses, so each keystroke does not send a request.
  const applyFilters = useDebounceFn(showFirstPage, SEARCH_DELAY_MS)

  function goToPage(target: number) {
    if (store.loading) return
    page.value = Math.min(Math.max(1, target), totalPages.value)
    void fetchPage()
  }

  function setLetter(value: string) {
    letter.value = letter.value === value ? '' : value
    void applyFilters()
  }

  function clearFilters() {
    search.value = ''
    artist.value = ''
    difficulty.value = ''
    genre.value = ''
    letter.value = ''
    void showFirstPage()
  }

  return {
    search,
    artist,
    difficulty,
    genre,
    letter,
    page,
    sortBy,
    sortOrder,
    totalPages,
    pageNumbers,
    hasFilters,
    fetchPage,
    showFirstPage,
    applyFilters,
    goToPage,
    setLetter,
    clearFilters,
  }
}

export type LibraryQuery = ReturnType<typeof useLibraryQuery>
