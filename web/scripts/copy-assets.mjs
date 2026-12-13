// Copies ../assets/* and ./sample/* into public/ so the static build is self contained.
import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, "..");
const pub = join(web, "public");
mkdirSync(pub, { recursive: true });

const src = join(web, "..", "assets");
if (!existsSync(src)) {
  console.error(`assets folder not found: ${src}`);
  process.exit(1);
}
const dst = join(pub, "assets");
rmSync(dst, { recursive: true, force: true });
cpSync(src, dst, {
  recursive: true,
  filter: (p) => !p.includes("_src"),
});

const sample = join(web, "sample");
if (existsSync(sample)) {
  const sdst = join(pub, "sample");
  rmSync(sdst, { recursive: true, force: true });
  cpSync(sample, sdst, { recursive: true });
}
console.log("assets copied to web/public");
