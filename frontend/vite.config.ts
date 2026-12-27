import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  base: './', // works on GitHub Pages, where the site is not at the root
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
