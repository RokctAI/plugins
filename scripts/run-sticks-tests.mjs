// Runs every plugins/<id>/sticks/*.test.ts with tsx. Works on Node 20+
// (no reliance on shell or node --test glob support).
import { existsSync, readdirSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { join } from "node:path";

const root = new URL("..", import.meta.url).pathname.replace(
  /^\/([A-Za-z]:)/,
  "$1",
);
const files = readdirSync(join(root, "plugins"), { withFileTypes: true })
  .filter((d) => d.isDirectory() && !d.name.startsWith("_"))
  .flatMap((d) => {
    const dir = join("plugins", d.name, "sticks");
    if (!existsSync(join(root, dir))) return [];
    return readdirSync(join(root, dir))
      .filter((f) => f.endsWith(".test.ts"))
      .map((f) => join(dir, f));
  });

if (files.length === 0) {
  console.log("No Sticks tests found.");
  process.exit(0);
}

const result = spawnSync("npx", ["tsx", "--test", ...files], {
  cwd: root,
  stdio: "inherit",
  shell: true,
});
process.exit(result.status ?? 1);
