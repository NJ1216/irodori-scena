import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { lineFields, settingsFields } from "./projectSaveIntent";

const source = readFileSync("server/modules/project_patch_service.py", "utf8");

function serverFields(name: string): Set<string> {
  const body = new RegExp(`^${name}\\s*=\\s*frozenset\\(\\{([^}]*)\\}\\)`, "m").exec(source)?.[1];
  if (!body) throw new Error(`${name} not found in project_patch_service.py`);
  return new Set([...body.matchAll(/"([^"]+)"/g)].map((match) => match[1]));
}

describe("save intent allow-lists match the server patch service", () => {
  it.each([
    ["LINE_FIELDS", lineFields],
    ["SETTINGS_FIELDS", settingsFields],
  ] as const)("client %s is a subset of the server list", (name, client) => {
    const server = serverFields(name);
    expect(server.size).toBeGreaterThan(0);
    expect([...client].filter((key) => !server.has(key))).toEqual([]);
  });
});
