import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

const entry = fileURLToPath(new URL("../web/entry.js", import.meta.url));

function page(sceneJson, bundle) {
  return `<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:">
<title>LOW POLY DIRECTOR</title>
<style>
  :root { color-scheme: dark; font-family: system-ui, sans-serif; --scene-ratio: 1.7778; }
  *, *::before, *::after { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: clamp(1rem, 4vw, 2.5rem); background: #121419; color: #f1eee8; }
  main { display: grid; gap: 0.85rem; width: min(100%, calc(75vh * var(--scene-ratio))); min-width: 0; }
  h1 { font-size: clamp(1rem, 2.8vw, 1.3rem); font-weight: 600; margin: 0; overflow-wrap: anywhere; }
  canvas { display: block; width: 100%; height: auto; aspect-ratio: var(--scene-ratio); background: #080a10; }
  .controls { display: flex; align-items: center; gap: clamp(0.5rem, 2vw, 1rem); }
  button { border: 1px solid #51452f; border-radius: 0.4rem; padding: 0.45rem 0.7rem; background: #292317; color: #f6d99e; font: inherit; font-size: 0.85rem; cursor: pointer; }
  button:disabled { opacity: 0.55; cursor: default; }
  input { flex: 1; min-width: 0; accent-color: #edbd6f; }
  #counter { white-space: nowrap; font-size: 0.8rem; font-variant-numeric: tabular-nums; color: #bdb7ad; }
  #error { color: #ffa399; margin: 0; }
  .capture { display: block; padding: 0; overflow: hidden; }
  .capture main { display: block; width: 100vw; }
  .capture h1, .capture .controls { display: none; }
  .capture canvas { width: 100vw; height: 100vh; }
</style>
</head>
<body>
<main>
  <h1>LOW POLY DIRECTOR</h1>
  <canvas id="viewport" aria-label="Visualização da cena"></canvas>
  <div class="controls" aria-label="Controles de reprodução">
    <button id="toggle" type="button">Reproduzir</button>
    <input id="seek" type="range" min="1" value="1" step="1" aria-label="Quadro">
    <span id="counter"></span>
  </div>
  <p id="error" role="alert" hidden></p>
</main>
<script id="scene-spec" type="application/json">${sceneJson}</script>
<script>${bundle}</script>
</body>
</html>
`;
}

async function main() {
  const { values } = parseArgs({ options: { spec: { type: "string" }, out: { type: "string" } } });
  if (!values.spec || !values.out) {
    throw new Error("Uso: node scripts/build-preview.mjs --spec CENA.json --out DIRETÓRIO");
  }

  const scene = JSON.parse(await readFile(values.spec, "utf8"));
  const sceneJson = JSON.stringify(scene).replaceAll("<", "\\u003c");
  const universalModels = new Set((scene.objects ?? [])
    .filter(object => object.kind === 'actor' && (object.actor?.motion || ['universal_male', 'universal_female'].includes(object.actor?.model)))
    .map(object => object.actor?.model ?? 'universal_male'));
  const result = await build({
    entryPoints: [entry],
    bundle: true,
    loader: { ".glb": "binary" },
    plugins: [{
      name: 'include-used-universal-models',
      setup(bundler) {
        bundler.onLoad({ filter: /universal-animation-1\.glb$/ }, args => {
          const name = args.path.split('/').at(-1);
          const needed = name === 'universal-animation-1.glb' && universalModels.size > 0;
          return needed ? undefined : { contents: 'export default new Uint8Array(0);', loader: 'js' };
        });
      },
    }],
    write: false,
    minify: true,
    legalComments: "inline",
    platform: "browser",
    format: "iife",
    target: "es2022",
  });
  const bundle = result.outputFiles[0].text.replace(/<\/script/gi, "<\\/script");
  await mkdir(values.out, { recursive: true });
  await writeFile(join(values.out, "scene.html"), page(sceneJson, bundle));
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
