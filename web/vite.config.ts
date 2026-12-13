import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev only: the local run API sends no CORS headers, so proxy /runs to it.
// Load a real run with  http://localhost:5199/?run=/runs/box05
export default defineConfig({
  base: "./",
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1600 },
  server: { proxy: { "/runs": "http://127.0.0.1:8011" } },
  preview: { proxy: { "/runs": "http://127.0.0.1:8011" } },
});
