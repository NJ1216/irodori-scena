/// <reference types="node" />
import { readFileSync } from "node:fs";

// Vitest does not process CSS `?raw` imports, so style tests read the stylesheets from disk.
export const readStyle = (name: string) => readFileSync(`src/styles/${name}`, "utf8");
