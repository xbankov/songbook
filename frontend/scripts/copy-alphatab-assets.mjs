/**
 * Copy alphaTab's music font and SoundFont into public/ before the dev server
 * starts. The Vite plugin does this too, but its buildStart hook can race the
 * first page load on a clean checkout (notably in CI e2e), leaving the font
 * and SoundFont 404ing.
 */
import { cp } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = resolve(root, 'node_modules/@coderline/alphatab/dist')

for (const directory of ['font', 'soundfont']) {
  await cp(resolve(source, directory), resolve(root, 'public', directory), {
    recursive: true,
    force: true,
  })
}
