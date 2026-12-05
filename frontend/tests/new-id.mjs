// Verify the actual TypeScript UUID helper in an HTTP-like context with no randomUUID.
import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import ts from "typescript";

const source = readFileSync(new URL("../src/shared/api.ts", import.meta.url), "utf8");
const ast = ts.createSourceFile("api.ts", source, ts.ScriptTarget.Latest, true);
const fn = ast.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === "newId");
assert.ok(fn, "newId function missing");
const js = ts.transpile(fn.getText(ast).replace("export ", ""), {target: ts.ScriptTarget.ES2020});
const context = vm.createContext({crypto: {getRandomValues: (b) => webcrypto.getRandomValues(b)}});
vm.runInContext(js, context);
const ids = Array.from({length: 1000}, () => context.newId());
assert.equal(new Set(ids).size, ids.length);
for (const id of ids) assert.match(id, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
console.log("HTTP UUID fallback: 1000 unique valid UUIDv4 identifiers passed");
