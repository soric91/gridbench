import { defineConfig } from '@rsbuild/core';
import { pluginReact } from '@rsbuild/plugin-react';
import { pluginTailwindcss } from '@rsbuild/plugin-tailwindcss';

const BACKEND = process.env.GRIDBENCH_BACKEND ?? 'http://127.0.0.1:8095';

// Docs: https://rsbuild.rs/config/
export default defineConfig({
  plugins: [pluginReact(), pluginTailwindcss()],
  html: { title: 'GridBench — Simulador de planta eléctrica', favicon: './public/favicon.svg' },
  server: {
    port: 3000,
    proxy: {
      '/api': BACKEND,
      '/ws': { target: BACKEND, ws: true },
    },
  },
});
