import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "./",
  server: {
    host: "127.0.0.1",
    port: 43330,
    strictPort: true,
    proxy: {
      "/health": "http://127.0.0.1:43300",
      "/presets": "http://127.0.0.1:43300",
      "/projects": "http://127.0.0.1:43300",
      "/ui": "http://127.0.0.1:43300",
      "/pipeline": "http://127.0.0.1:43300",
      "/ai": "http://127.0.0.1:43300",
      "/pair": "http://127.0.0.1:43300",
      "/mac": "http://127.0.0.1:43300",
    },
  },
  preview: {
    host: "127.0.0.1",
    port: 43330,
  },
});
