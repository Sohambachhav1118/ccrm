import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The build is one file with a fixed name beside the stylesheet, so Django can serve it like any other
// static file and add its own cache-busting name in production.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: resolve(import.meta.dirname, "../crm/static/crm"),
    emptyOutDir: false,
    rollupOptions: {
      input: resolve(import.meta.dirname, "src/main.jsx"),
      output: { entryFileNames: "app.js", inlineDynamicImports: true },
    },
  },
  test: { environment: "jsdom", globals: true },
});
