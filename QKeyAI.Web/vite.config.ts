import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  build: { outDir: '../QKeyAI.API/wwwroot', emptyOutDir: true },
  server: { port: 5173, proxy: { '/api': 'http://localhost:8600' } },
});
