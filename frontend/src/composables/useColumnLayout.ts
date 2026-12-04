import { ref } from 'vue'

// Song view column layout (#197). The choice is per device: a phone and a
// desktop need different layouts, so it lives in localStorage rather than in
// the shared server settings (which stay the print/PDF default).

export type ColumnLayout = 'auto' | '1' | '2'

const STORAGE_KEY = 'songbook:column-layout'
const LAYOUTS: readonly ColumnLayout[] = ['auto', '1', '2']

/** A column narrower than this is too cramped for chord sheets. */
export const MIN_COLUMN_PX = 360

function storedLayout(): ColumnLayout {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return LAYOUTS.includes(raw as ColumnLayout) ? (raw as ColumnLayout) : 'auto'
  } catch {
    return 'auto'
  }
}

const layout = ref<ColumnLayout>(storedLayout())

function setLayout(value: ColumnLayout) {
  layout.value = value
  try {
    localStorage.setItem(STORAGE_KEY, value)
  } catch {
    // Private mode or full storage: keep the choice for this session only.
  }
}

/**
 * Whether two columns fit: each column must be at least MIN_COLUMN_PX wide
 * and hold the longest line without wrapping.
 */
export function twoColumnsFit(
  bodyWidth: number,
  gapPx: number,
  charWidth: number,
  longestLine: number,
): boolean {
  if (bodyWidth <= 0 || charWidth <= 0) return false
  const column = (bodyWidth - gapPx) / 2
  return column >= MIN_COLUMN_PX && longestLine * charWidth <= column
}

export function useColumnLayout() {
  return { layout, setLayout }
}
