import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "./",
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/health": "http://127.0.0.1:8765",
      "/presets": "http://127.0.0.1:8765",
      "/projects": "http://127.0.0.1:8765",
      "/ui": "http://127.0.0.1:8765",
      "/pipeline": "http://127.0.0.1:8765",
      "/ai": "http://127.0.0.1:8765",
      "/pair": "http://127.0.0.1:8765",
      "/mac": "http://127.0.0.1:8765",
    },
  },
});
