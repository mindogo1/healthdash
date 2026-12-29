// Puts the app's pages into www/: HealthDash's own pages plus the offline part.
import { build } from 'esbuild';
import { cp, mkdir, rm } from 'node:fs/promises';

const here = name => new URL(name, import.meta.url).pathname;
await rm(here('www'), { recursive: true, force: true });
await mkdir(here('www'));
await build({ entryPoints: [here('src/main.js')], outfile: here('www/main.js'), bundle: true, format: 'iife', minify: true, target: ['chrome100', 'safari15'],
  nodePaths: [here('node_modules')] });
await cp(here('../healthdash/app/static/style.css'), here('www/style.css'));
for (const name of ['index.html', 'companion.css']) await cp(here(`src/${name}`), here(`www/${name}`));
