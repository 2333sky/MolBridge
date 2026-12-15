import { defineConfig } from "vite";
export default defineConfig({
  base: "/studio/",
  server: {
    fs: { allow: [".", "../tests/data"] },
    proxy: {
      "/v1": "http://127.0.0.1:8787",
      "/health": "http://127.0.0.1:8787",
    },
  },
  build: { chunkSizeWarningLimit: 6000 },
  assetsInclude: ["**/*.pdb"],
});
