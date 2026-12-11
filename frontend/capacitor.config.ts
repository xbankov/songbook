import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  // The Android package name. Signed release builds must keep it forever:
  // a device treats a different package name as a different app.
  appId: 'io.github.xbankov.songbook',
  appName: 'Songbook',
  // `npm run build` writes the web app here; `cap sync` copies it into the
  // native project.
  webDir: 'dist',
}

export default config
