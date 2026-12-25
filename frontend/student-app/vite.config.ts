import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { VitePWA } from 'vite-plugin-pwa'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      // injectManifest (not the default generateSW) — needed for the
      // custom 'push'/'notificationclick' handlers in src/sw.ts (see
      // CLAUDE.md's Rush hour alerts + Deals/Offers section). generateSW's
      // auto-generated Workbox SW has no hook for arbitrary event
      // listeners.
      strategies: 'injectManifest',
      srcDir: 'src',
      filename: 'sw.ts',
      // 'prompt' + registration in src/lib/AppUpdatePrompt.tsx: web users
      // get a "New version available" pill; the native app registers no
      // service worker at all (live updates replace the files under it).
      registerType: 'prompt',
      injectRegister: false,
      includeAssets: ['icon.svg'],
      manifest: {
        name: 'CUB Eats',
        short_name: 'CUB Eats',
        description: 'Campus food delivery for Constructor University Bremen',
        theme_color: '#1E63C4',
        background_color: '#ffffff',
        display: 'standalone',
        start_url: '/',
        icons: [
          { src: '/icon.svg', sizes: 'any', type: 'image/svg+xml', purpose: 'any' },
          { src: '/icon.svg', sizes: 'any', type: 'image/svg+xml', purpose: 'maskable' },
        ],
      },
    }),
  ],
})
