import fs from "node:fs";
import path from "node:path";

const FILE_NAME = "THIRD_PARTY_NOTICES.txt";
const LICENSE_FILE = /^(licen[cs]e|copying|notice)/i;
const RULE = "=".repeat(80);

/** Texts for packages that ship no license file, or that embed something with its own. */
const EXTRA_TEXTS = path.resolve(__dirname, "licenses");

/**
 * The parts of Rollup's plugin API used below. The frontend and desktop builds
 * each install their own Vite, and the Plugin types of the two don't match.
 */
interface BuildContext {
  getWatchFiles(): string[];
  emitFile(file: { type: "asset"; fileName: string; source: string }): string;
  error(message: string): never;
}
type OutputBundle = Record<
  string,
  { type: "asset" } | { type: "chunk"; modules: Record<string, { renderedLength: number }> }
>;

function packageDir(moduleId: string): string | undefined {
  const file = moduleId.replace(/\0/g, "").split("?")[0].replace(/\\/g, "/");
  return /^.*\/node_modules\/(?:@[^/]+\/)?[^/]+(?=\/)/.exec(file)?.[0];
}

function readExtraText(name: string): string[] {
  const file = path.join(EXTRA_TEXTS, `${name}.txt`);
  return fs.existsSync(file) ? [fs.readFileSync(file, "utf8")] : [];
}

function licenseText(dir: string, name: string): string {
  const texts = fs
    .readdirSync(dir)
    .filter((file) => LICENSE_FILE.test(file))
    .sort()
    .map((file) => fs.readFileSync(path.join(dir, file), "utf8"));
  // "@scope/name" is looked up as "@scope__name.txt", then "@scope.txt" for the whole scope.
  texts.push(...readExtraText(name.replace("/", "__")));
  if (texts.length === 0 && name.startsWith("@")) {
    texts.push(...readExtraText(name.split("/")[0]));
  }
  return texts.map((text) => text.replace(/\r\n/g, "\n").trim()).join("\n\n");
}

/**
 * Writes the license of every npm package that ends up in the build to
 * THIRD_PARTY_NOTICES.txt, next to the bundle. The build fails if a package has
 * no license text, so a new dependency can't be shipped without its notice.
 */
export function thirdPartyNotices() {
  return {
    name: "third-party-notices",
    apply: "build" as const,
    generateBundle(this: BuildContext, _options: unknown, bundle: OutputBundle) {
      const moduleIds = Object.values(bundle).flatMap((output) =>
        output.type === "chunk"
          ? Object.entries(output.modules)
              .filter(([, module]) => module.renderedLength > 0)
              .map(([id]) => id)
          : [],
      );
      // Tailwind inlines CSS imports itself, so those are watched files, not modules.
      moduleIds.push(...this.getWatchFiles().filter((file) => file.endsWith(".css")));

      const packagesByText = new Map<string, Set<string>>();
      for (const dir of new Set(moduleIds.map(packageDir))) {
        if (!dir) {
          continue;
        }
        const { name, version, license } = JSON.parse(
          fs.readFileSync(path.join(dir, "package.json"), "utf8"),
        );
        const text = licenseText(dir, name);
        if (!text) {
          this.error(`${name} ships no license file. Add its license text to ${EXTRA_TEXTS}.`);
        }
        const packages = packagesByText.get(text) ?? new Set();
        packagesByText.set(text, packages.add(`${name} ${version} (${license})`));
      }

      const sections = [...packagesByText]
        .map(([text, packages]) => ({ text, title: [...packages].sort().join("\n") }))
        .sort((a, b) => (a.title < b.title ? -1 : 1))
        .map(({ text, title }) => `${RULE}\n${title}\n${RULE}\n\n${text}\n`);

      if (sections.length > 0) {
        this.emitFile({ type: "asset", fileName: FILE_NAME, source: sections.join("\n\n") });
      }
    },
  };
}
