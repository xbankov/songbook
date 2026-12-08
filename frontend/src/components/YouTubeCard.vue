<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps<{
  videoId: string
  songTitle: string
}>()

// Owned by the parent so the player survives the page swapping to and from
// performance mode.
const playing = defineModel<boolean>('playing', { required: true })

const emit = defineEmits<{
  change: []
  remove: []
}>()

// Autoplay only right after the user presses play. A remount that restores a
// playing card loads the player without starting the video.
const autoplay = ref(false)
const menuOpen = ref(false)
const menuToggle = ref<HTMLButtonElement | null>(null)
const menu = ref<HTMLElement | null>(null)

function play() {
  autoplay.value = true
  playing.value = true
}

function embedUrl(): string {
  const base = `https://www.youtube-nocookie.com/embed/${props.videoId}`
  return autoplay.value ? `${base}?autoplay=1` : base
}

function watchUrl(): string {
  return `https://www.youtube.com/watch?v=${props.videoId}`
}

function menuItems(): HTMLElement[] {
  return Array.from(menu.value?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])
}

async function openMenu() {
  menuOpen.value = true
  await nextTick()
  menuItems()[0]?.focus()
}

function closeMenu(returnFocus = false) {
  if (!menuOpen.value) return
  menuOpen.value = false
  if (returnFocus) menuToggle.value?.focus()
}

function toggleMenu() {
  if (menuOpen.value) closeMenu()
  else void openMenu()
}

function onMenuKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    closeMenu(true)
    return
  }
  // Let Tab move focus as usual, but do not leave the menu open behind it.
  // A focusout check would also fire on browsers that do not focus buttons
  // on click, and close the menu before the click lands.
  if (event.key === 'Tab') {
    closeMenu()
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  event.preventDefault()
  const items = menuItems()
  const current = items.indexOf(document.activeElement as HTMLElement)
  const step = event.key === 'ArrowDown' ? 1 : -1
  items[(current + step + items.length) % items.length]?.focus()
}

function choose(action: 'change' | 'remove') {
  // Keep focus on the card while the parent saves; the menu item is gone.
  closeMenu(true)
  if (action === 'change') emit('change')
  else emit('remove')
}

function onDocumentPointerDown(event: PointerEvent) {
  const target = event.target as Node
  if (menu.value?.contains(target) || menuToggle.value?.contains(target)) return
  closeMenu()
}

watch(menuOpen, (open) => {
  if (open) document.addEventListener('pointerdown', onDocumentPointerDown)
  else document.removeEventListener('pointerdown', onDocumentPointerDown)
})

watch(
  () => props.videoId,
  () => {
    autoplay.value = false
    closeMenu()
  },
)

onBeforeUnmount(() => document.removeEventListener('pointerdown', onDocumentPointerDown))

// Lets the parent put keyboard focus back on the card after a form that
// replaced it closes.
defineExpose({ focus: () => menuToggle.value?.focus() })
</script>

<template>
  <section class="youtube-card" aria-label="Video">
    <div class="youtube-frame">
      <iframe
        v-if="playing"
        :src="embedUrl()"
        :title="`YouTube video: ${songTitle}`"
        allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
        referrerpolicy="strict-origin-when-cross-origin"
      ></iframe>
      <!-- A local placeholder: nothing is loaded from YouTube until play. -->
      <button
        v-else
        type="button"
        class="youtube-facade"
        :aria-label="`Play video: ${songTitle}`"
        @click="play"
      >
        <span class="youtube-play" aria-hidden="true">▶</span>
        <span class="youtube-facade-text">
          <span class="youtube-facade-title">{{ songTitle }}</span>
          <span class="youtube-facade-source">YouTube · loads when you press play</span>
        </span>
      </button>
    </div>
    <div class="youtube-bar">
      <span class="youtube-bar-label">Video</span>
      <div class="youtube-menu-wrap">
        <button
          ref="menuToggle"
          type="button"
          class="youtube-menu-toggle"
          aria-label="Video options"
          aria-haspopup="menu"
          :aria-expanded="menuOpen"
          @click="toggleMenu"
        >
          ⋯
        </button>
        <div
          v-if="menuOpen"
          ref="menu"
          class="youtube-menu"
          role="menu"
          aria-label="Video options"
          @keydown="onMenuKeydown"
        >
          <a
            role="menuitem"
            :href="watchUrl()"
            target="_blank"
            rel="noopener noreferrer"
            @click="closeMenu()"
            >Open on YouTube</a
          >
          <button role="menuitem" type="button" @click="choose('change')">Change link</button>
          <button role="menuitem" type="button" class="danger" @click="choose('remove')">
            Remove video
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.youtube-card {
  width: 100%;
  max-width: 360px;
  min-width: 0;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
}
.youtube-frame {
  aspect-ratio: 16 / 9;
  background: #111;
  border-radius: 6px 6px 0 0;
  overflow: hidden;
}
.youtube-frame iframe {
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
}
.youtube-facade {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0.75rem;
  width: 100%;
  height: 100%;
  padding: 0.75rem;
  background: #111;
  color: #fff;
  border: 0;
  cursor: pointer;
  text-align: left;
}
.youtube-facade:focus-visible,
.youtube-menu-toggle:focus-visible,
.youtube-menu [role='menuitem']:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.youtube-play {
  flex: none;
  display: grid;
  place-items: center;
  width: 3rem;
  height: 2.1rem;
  border-radius: 8px;
  background: #c00;
  font-size: 1rem;
}
.youtube-facade-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.youtube-facade-title {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.youtube-facade-source {
  font-size: 0.75rem;
  opacity: 0.75;
}
.youtube-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.2rem 0.4rem 0.2rem 0.6rem;
}
.youtube-bar-label {
  font-size: 0.8rem;
  color: var(--text-muted);
}
.youtube-menu-wrap {
  position: relative;
}
.youtube-menu-toggle {
  min-width: 2.25rem;
  min-height: 2.25rem;
  background: none;
  border: 1px solid transparent;
  border-radius: 4px;
  color: var(--text);
  font-size: 1.2rem;
  cursor: pointer;
}
.youtube-menu {
  position: absolute;
  right: 0;
  bottom: 100%;
  z-index: 20;
  display: flex;
  flex-direction: column;
  min-width: 11rem;
  padding: 0.25rem 0;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
}
.youtube-menu [role='menuitem'] {
  padding: 0.5rem 0.75rem;
  background: none;
  border: 0;
  color: var(--text);
  font: inherit;
  font-size: 0.9rem;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
}
.youtube-menu [role='menuitem']:hover {
  background: var(--hover);
}
.youtube-menu .danger {
  color: var(--danger);
}
@media print {
  .youtube-card {
    display: none !important;
  }
}
</style>
