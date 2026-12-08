import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { useSongSelection } from './useSongSelection'

function setup(ids: string[]) {
  const visible = ref(ids)
  const selection = useSongSelection(() => visible.value)
  return { visible, selection }
}

describe('useSongSelection', () => {
  it('toggles single songs', () => {
    const { selection } = setup(['a', 'b'])
    selection.toggle('a')
    expect(selection.selectedIds.value).toEqual(['a'])
    expect(selection.allSelected.value).toBe(false)
    selection.toggle('b')
    expect(selection.allSelected.value).toBe(true)
    selection.toggle('a')
    expect(selection.selectedIds.value).toEqual(['b'])
  })

  it('is never all selected when no song is shown', () => {
    const { selection } = setup([])
    expect(selection.allSelected.value).toBe(false)
  })

  it('selects and clears the visible songs and keeps other pages', () => {
    const { visible, selection } = setup(['a', 'b'])
    selection.toggle('a')
    selection.toggleAll()
    expect(selection.selectedIds.value).toEqual(['a', 'b'])

    visible.value = ['c', 'd']
    expect(selection.allSelected.value).toBe(false)
    selection.toggleAll()
    expect(selection.selectedIds.value).toEqual(['a', 'b', 'c', 'd'])
    selection.toggleAll()
    expect(selection.selectedIds.value).toEqual(['a', 'b'])
  })

  it('removes a deleted song from the selection', () => {
    const { selection } = setup(['a', 'b'])
    selection.toggle('a')
    selection.deselect('a')
    selection.deselect('missing')
    expect(selection.selectedIds.value).toEqual([])
  })
})
