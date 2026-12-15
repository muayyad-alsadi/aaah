#!/usr/bin/env node
/**
 * JS/TS AST refactoring engine backed by raw TypeScript ts.LanguageService.
 * Zero npm dependencies: dynamically resolves target repo's typescript first,
 * then NODE_PATH / global typescript.
 */

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";

const SOURCE_EXTENSIONS = new Set([
  ".ts",
  ".tsx",
  ".mts",
  ".cts",
  ".js",
  ".jsx",
  ".mjs",
  ".cjs",
]);

const JS_EXTENSIONS = new Set([".js", ".jsx", ".mjs", ".cjs"]);

const SKIP_DIRS = new Set([
  ".git",
  "node_modules",
  "dist",
  "build",
  ".venv",
  "__pycache__",
  ".next",
  ".nuxt",
  "coverage",
]);

function normPath(p) {
  return path.resolve(p);
}

function walkUpDirs(startDir) {
  const dirs = [];
  let cur = path.resolve(startDir);
  while (true) {
    dirs.push(cur);
    const parent = path.dirname(cur);
    if (parent === cur) {
      break;
    }
    cur = parent;
  }
  return dirs;
}

function tryLoadTsFromPath(tsFilePath) {
  if (!tsFilePath || !fs.existsSync(tsFilePath)) {
    return null;
  }
  try {
    const req = createRequire(import.meta.url);
    const mod = req(tsFilePath);
    return mod && mod.createLanguageService ? mod : null;
  } catch {
    return null;
  }
}

function tryResolveTsFromDir(dir) {
  const direct = path.join(dir, "node_modules", "typescript", "lib", "typescript.js");
  const loaded = tryLoadTsFromPath(direct);
  if (loaded) {
    return loaded;
  }
  try {
    const req = createRequire(path.join(dir, "package.json"));
    const resolved = req.resolve("typescript");
    return tryLoadTsFromPath(resolved);
  } catch {
    return null;
  }
}

function getStaticGlobalNodeModulesDirs() {
  const dirs = [];
  if (process.env.NODE_PATH) {
    for (const entry of process.env.NODE_PATH.split(path.delimiter)) {
      if (entry) {
        dirs.push(entry);
      }
    }
  }
  const nodePrefixLib = path.resolve(
    path.dirname(process.execPath),
    "..",
    "lib",
    "node_modules",
  );
  dirs.push(
    nodePrefixLib,
    "/usr/lib/node_modules",
    "/usr/local/lib/node_modules",
    "/usr/lib64/node_modules",
    path.join(os.homedir(), ".npm-global", "lib", "node_modules"),
    path.join(os.homedir(), ".local", "lib", "node_modules"),
  );
  return [...new Set(dirs)];
}

function resolveTypeScript(startDirs) {
  const visited = new Set();
  for (const start of startDirs) {
    if (!start) {
      continue;
    }
    for (const dir of walkUpDirs(start)) {
      if (visited.has(dir)) {
        continue;
      }
      visited.add(dir);
      const ts = tryResolveTsFromDir(dir);
      if (ts) {
        return ts;
      }
    }
  }
  for (const globalDir of getStaticGlobalNodeModulesDirs()) {
    const candidate = path.join(globalDir, "typescript", "lib", "typescript.js");
    const ts = tryLoadTsFromPath(candidate);
    if (ts) {
      return ts;
    }
  }
  try {
    const npmRoot = execFileSync("npm", ["root", "-g"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
      timeout: 3000,
    }).trim();
    if (npmRoot) {
      const ts = tryLoadTsFromPath(
        path.join(npmRoot, "typescript", "lib", "typescript.js"),
      );
      if (ts) {
        return ts;
      }
    }
  } catch {
    // npm may be unavailable
  }
  return null;
}

function requireTypeScript(startDirs) {
  const ts = resolveTypeScript(startDirs);
  if (!ts) {
    throw new Error(
      "typescript package not found; install it in your project (npm i -D typescript) or globally (npm i -g typescript)",
    );
  }
  return ts;
}

function scriptKindFromPath(ts, filePath) {
  const ext = path.extname(filePath).toLowerCase();
  switch (ext) {
    case ".ts":
    case ".mts":
    case ".cts":
      return ts.ScriptKind.TS;
    case ".tsx":
      return ts.ScriptKind.TSX;
    case ".js":
    case ".mjs":
    case ".cjs":
      return ts.ScriptKind.JS;
    case ".jsx":
      return ts.ScriptKind.JSX;
    default:
      return ts.ScriptKind.Unknown;
  }
}

function runValidate(targetPath) {
  if (!targetPath) {
    process.stderr.write("Usage: ts_refactor.mjs --validate <filepath>\n");
    return 1;
  }
  const absPath = normPath(targetPath);
  if (!fs.existsSync(absPath)) {
    process.stderr.write(`File not found: ${targetPath}\n`);
    return 1;
  }
  const ts = resolveTypeScript([path.dirname(absPath), process.cwd()]);
  if (!ts) {
    return 0;
  }
  const content = fs.readFileSync(absPath, "utf8");
  const sf = ts.createSourceFile(
    absPath,
    content,
    ts.ScriptTarget.Latest,
    true,
    scriptKindFromPath(ts, absPath),
  );
  const diagnostics = Array.isArray(sf.parseDiagnostics) ? sf.parseDiagnostics : [];
  if (diagnostics.length === 0) {
    return 0;
  }
  for (const diag of diagnostics) {
    const pos = typeof diag.start === "number" ? diag.start : 0;
    const { line, character } = sf.getLineAndCharacterOfPosition(pos);
    const msg = ts.flattenDiagnosticMessageText(diag.messageText, " ");
    process.stderr.write(`${targetPath}:${line + 1}:${character + 1}: ${msg}\n`);
  }
  return 1;
}

function findConfigFile(startFile, absRoot) {
  const rootNorm = normPath(absRoot);
  let cur = path.dirname(normPath(startFile));
  while (true) {
    for (const name of ["tsconfig.json", "jsconfig.json"]) {
      const candidate = path.join(cur, name);
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        return candidate;
      }
    }
    if (cur === rootNorm) {
      break;
    }
    const parent = path.dirname(cur);
    if (parent === cur) {
      break;
    }
    if (!cur.startsWith(rootNorm + path.sep) && cur !== rootNorm) {
      break;
    }
    cur = parent;
  }
  return null;
}

function walkSourceFiles(rootDir) {
  const results = [];
  function visit(dir) {
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (entry.isDirectory()) {
        if (!SKIP_DIRS.has(entry.name)) {
          visit(path.join(dir, entry.name));
        }
      } else if (entry.isFile()) {
        const ext = path.extname(entry.name).toLowerCase();
        if (SOURCE_EXTENSIONS.has(ext)) {
          results.push(path.join(dir, entry.name));
        }
      }
    }
  }
  visit(rootDir);
  return results;
}

function loadProjectConfig(ts, absRoot, targetPath) {
  const configPath = findConfigFile(targetPath, absRoot);
  const isJsTarget = JS_EXTENSIONS.has(path.extname(targetPath).toLowerCase());
  if (configPath) {
    const configDir = path.dirname(configPath);
    const readRes = ts.readConfigFile(configPath, ts.sys.readFile);
    if (readRes.error) {
      const msg = ts.flattenDiagnosticMessageText(readRes.error.messageText, "\n");
      throw new Error(`Failed to read ${configPath}: ${msg}`);
    }
    const parsed = ts.parseJsonConfigFileContent(readRes.config, ts.sys, configDir);
    const compilerOptions = { ...parsed.options };
    if (isJsTarget || path.basename(configPath) === "jsconfig.json") {
      compilerOptions.allowJs = true;
    }
    const fileNames = parsed.fileNames.map((f) => normPath(f));
    if (fs.existsSync(targetPath) && !fileNames.includes(targetPath)) {
      fileNames.push(targetPath);
    }
    return { configDir, compilerOptions, fileNames };
  }

  const compilerOptions = {
    allowJs: true,
    jsx: ts.JsxEmit.Preserve,
    target: ts.ScriptTarget.ESNext,
    module: ts.ModuleKind.NodeNext,
    moduleResolution: ts.ModuleResolutionKind.NodeNext,
  };
  const fileNames = walkSourceFiles(absRoot).map((f) => normPath(f));
  if (fs.existsSync(targetPath) && !fileNames.includes(targetPath)) {
    fileNames.push(targetPath);
  }
  return { configDir: absRoot, compilerOptions, fileNames };
}

class VirtualProject {
  constructor(ts, absRoot, targetPath) {
    this.ts = ts;
    this.absRoot = normPath(absRoot);
    const cfg = loadProjectConfig(ts, this.absRoot, targetPath);
    this.configDir = cfg.configDir;
    this.compilerOptions = cfg.compilerOptions;
    this.initialFileNames = new Set(cfg.fileNames);
    this.virtualFiles = new Map();
    this.originalFiles = new Map();
    this.deletedFiles = new Set();

    const self = this;
    this.host = {
      getScriptFileNames() {
        const set = new Set(self.initialFileNames);
        for (const f of self.virtualFiles.keys()) {
          set.add(f);
        }
        for (const f of self.deletedFiles) {
          set.delete(f);
        }
        return [...set];
      },
      getScriptVersion(fileName) {
        const norm = normPath(fileName);
        const entry = self.virtualFiles.get(norm);
        return String(entry ? entry.version : 0);
      },
      getScriptSnapshot(fileName) {
        const text = self.readFile(fileName);
        if (text === undefined) {
          return undefined;
        }
        return ts.ScriptSnapshot.fromString(text);
      },
      getCurrentDirectory() {
        return self.configDir;
      },
      getCompilationSettings() {
        return self.compilerOptions;
      },
      getDefaultLibFileName(options) {
        return ts.getDefaultLibFilePath(options);
      },
      fileExists(fileName) {
        const norm = normPath(fileName);
        if (self.deletedFiles.has(norm)) {
          return false;
        }
        if (self.virtualFiles.has(norm)) {
          return true;
        }
        return ts.sys.fileExists(fileName);
      },
      readFile(fileName) {
        return self.readFile(fileName);
      },
      readDirectory(rootDir, extensions, excludes, includes, depth) {
        const disk = ts.sys.readDirectory(rootDir, extensions, excludes, includes, depth);
        const set = new Set(disk.map((f) => normPath(f)));
        for (const f of self.deletedFiles) {
          set.delete(f);
        }
        const normRoot = normPath(rootDir);
        for (const f of self.virtualFiles.keys()) {
          if (f.startsWith(normRoot + path.sep)) {
            if (!extensions || extensions.some((ext) => f.endsWith(ext))) {
              set.add(f);
            }
          }
        }
        return [...set];
      },
      directoryExists(dirName) {
        if (ts.sys.directoryExists(dirName)) {
          return true;
        }
        const normDir = normPath(dirName);
        for (const f of self.virtualFiles.keys()) {
          if (f.startsWith(normDir + path.sep)) {
            return true;
          }
        }
        return false;
      },
      getDirectories(dirName) {
        return ts.sys.directoryExists(dirName) ? ts.sys.getDirectories(dirName) : [];
      },
      realpath(p) {
        const norm = normPath(p);
        if (self.virtualFiles.has(norm)) {
          return norm;
        }
        return ts.sys.realpath ? ts.sys.realpath(p) : p;
      },
    };

    this.service = ts.createLanguageService(this.host, ts.createDocumentRegistry());
  }

  readFile(fileName) {
    const norm = normPath(fileName);
    if (this.deletedFiles.has(norm)) {
      return undefined;
    }
    const entry = this.virtualFiles.get(norm);
    if (entry !== undefined) {
      return entry.content;
    }
    return this.ts.sys.readFile(fileName);
  }

  recordOriginal(norm) {
    if (!this.originalFiles.has(norm)) {
      if (fs.existsSync(norm) && fs.statSync(norm).isFile()) {
        this.originalFiles.set(norm, fs.readFileSync(norm, "utf8"));
      } else {
        this.originalFiles.set(norm, null);
      }
    }
  }

  setFile(fileName, content) {
    const norm = normPath(fileName);
    this.recordOriginal(norm);
    this.deletedFiles.delete(norm);
    const prev = this.virtualFiles.get(norm);
    this.virtualFiles.set(norm, {
      content,
      version: prev ? prev.version + 1 : 1,
    });
  }

  deleteFile(fileName) {
    const norm = normPath(fileName);
    this.recordOriginal(norm);
    this.virtualFiles.delete(norm);
    this.deletedFiles.add(norm);
  }

  applyFileTextChanges(fileTextChangesList) {
    if (!fileTextChangesList || fileTextChangesList.length === 0) {
      return;
    }
    for (const fileChange of fileTextChangesList) {
      const norm = normPath(fileChange.fileName);
      const current = this.readFile(norm) ?? "";
      const sorted = [...fileChange.textChanges].sort(
        (a, b) => b.span.start - a.span.start || b.span.length - a.span.length,
      );
      let updated = current;
      for (const tc of sorted) {
        const start = tc.span.start;
        const end = start + tc.span.length;
        updated = updated.slice(0, start) + tc.newText + updated.slice(end);
      }
      this.setFile(norm, updated);
    }
  }

  getSourceFile(fileName) {
    const norm = normPath(fileName);
    const program = this.service.getProgram();
    if (program) {
      const sf = program.getSourceFile(norm);
      if (sf) {
        return sf;
      }
    }
    const text = this.readFile(norm);
    if (text === undefined) {
      return null;
    }
    return this.ts.createSourceFile(
      norm,
      text,
      this.ts.ScriptTarget.Latest,
      true,
      scriptKindFromPath(this.ts, norm),
    );
  }

  getChanges() {
    const allPaths = new Set([
      ...this.virtualFiles.keys(),
      ...this.deletedFiles,
    ]);
    const diffs = [];
    let changed = false;

    for (const norm of [...allPaths].sort()) {
      const orig = this.originalFiles.has(norm) ? this.originalFiles.get(norm) : null;
      const isDeleted = this.deletedFiles.has(norm);
      const next = isDeleted ? null : this.virtualFiles.get(norm)?.content ?? null;
      if (orig === next) {
        continue;
      }
      changed = true;
      const rel = path.relative(this.absRoot, norm).split(path.sep).join("/");
      diffs.push(createUnifiedDiff(rel, orig, next));
    }

    return { changed, diff: diffs.join("") };
  }

  commit() {
    for (const norm of this.deletedFiles) {
      if (fs.existsSync(norm)) {
        fs.unlinkSync(norm);
      }
    }
    for (const [norm, entry] of this.virtualFiles.entries()) {
      if (this.deletedFiles.has(norm)) {
        continue;
      }
      const orig = this.originalFiles.has(norm) ? this.originalFiles.get(norm) : null;
      if (orig === entry.content) {
        continue;
      }
      fs.mkdirSync(path.dirname(norm), { recursive: true });
      fs.writeFileSync(norm, entry.content, "utf8");
    }
  }

  dispose() {
    this.service.dispose();
  }
}

function splitLinesKeepContent(text) {
  if (text === "" || text === null) {
    return [];
  }
  const lines = text.split("\n");
  if (lines.length > 0 && lines[lines.length - 1] === "") {
    lines.pop();
  }
  return lines;
}

function computeLineDiffOps(oldLines, newLines) {
  const n = oldLines.length;
  const m = newLines.length;
  // Build LCS table
  const dp = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      if (oldLines[i] === newLines[j]) {
        dp[i][j] = dp[i + 1][j + 1] + 1;
      } else {
        dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
      }
    }
  }
  const ops = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (oldLines[i] === newLines[j]) {
      ops.push({ type: " ", line: oldLines[i], oldIdx: i + 1, newIdx: j + 1 });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push({ type: "-", line: oldLines[i], oldIdx: i + 1, newIdx: j + 1 });
      i++;
    } else {
      ops.push({ type: "+", line: newLines[j], oldIdx: i + 1, newIdx: j + 1 });
      j++;
    }
  }
  while (i < n) {
    ops.push({ type: "-", line: oldLines[i], oldIdx: i + 1, newIdx: j + 1 });
    i++;
  }
  while (j < m) {
    ops.push({ type: "+", line: newLines[j], oldIdx: i + 1, newIdx: j + 1 });
    j++;
  }
  return ops;
}

function createUnifiedDiff(relPath, oldText, newText, context = 3) {
  const oldHeader = oldText === null ? "/dev/null" : `a/${relPath}`;
  const newHeader = newText === null ? "/dev/null" : `b/${relPath}`;
  const oldLines = splitLinesKeepContent(oldText);
  const newLines = splitLinesKeepContent(newText);
  const ops = computeLineDiffOps(oldLines, newLines);

  const changeIndices = [];
  for (let idx = 0; idx < ops.length; idx++) {
    if (ops[idx].type !== " ") {
      changeIndices.push(idx);
    }
  }
  if (changeIndices.length === 0) {
    return "";
  }

  const hunks = [];
  let start = Math.max(0, changeIndices[0] - context);
  let end = Math.min(ops.length - 1, changeIndices[0] + context);
  for (let k = 1; k < changeIndices.length; k++) {
    const nextStart = Math.max(0, changeIndices[k] - context);
    const nextEnd = Math.min(ops.length - 1, changeIndices[k] + context);
    if (nextStart <= end + 1) {
      end = nextEnd;
    } else {
      hunks.push([start, end]);
      start = nextStart;
      end = nextEnd;
    }
  }
  hunks.push([start, end]);

  const out = [`--- ${oldHeader}\n`, `+++ ${newHeader}\n`];
  for (const [hStart, hEnd] of hunks) {
    const slice = ops.slice(hStart, hEnd + 1);
    let oldCount = 0;
    let newCount = 0;
    let oldStart = 0;
    let newStart = 0;
    for (const op of slice) {
      if (op.type === " " || op.type === "-") {
        if (oldStart === 0) {
          oldStart = op.oldIdx;
        }
        oldCount++;
      }
      if (op.type === " " || op.type === "+") {
        if (newStart === 0) {
          newStart = op.newIdx;
        }
        newCount++;
      }
    }
    if (oldCount === 0) {
      oldStart = Math.max(0, (slice[0]?.oldIdx ?? 1) - 1);
    }
    if (newCount === 0) {
      newStart = Math.max(0, (slice[0]?.newIdx ?? 1) - 1);
    }
    out.push(`@@ -${oldStart},${oldCount} +${newStart},${newCount} @@\n`);
    for (const op of slice) {
      out.push(`${op.type}${op.line}\n`);
    }
  }
  return out.join("");
}

function getPropertyNameText(ts, nameNode) {
  if (!nameNode) {
    return null;
  }
  if (
    ts.isIdentifier(nameNode) ||
    ts.isPrivateIdentifier(nameNode) ||
    ts.isStringLiteral(nameNode) ||
    ts.isNumericLiteral(nameNode)
  ) {
    return nameNode.text;
  }
  return null;
}

function findTopLevelDecl(ts, sf, targetName) {
  for (const stmt of sf.statements) {
    if (
      (ts.isFunctionDeclaration(stmt) ||
        ts.isClassDeclaration(stmt) ||
        ts.isInterfaceDeclaration(stmt) ||
        ts.isTypeAliasDeclaration(stmt) ||
        ts.isEnumDeclaration(stmt) ||
        ts.isModuleDeclaration(stmt)) &&
      stmt.name &&
      getPropertyNameText(ts, stmt.name) === targetName
    ) {
      return { nameNode: stmt.name, declNode: stmt };
    }
    if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (ts.isIdentifier(decl.name) && decl.name.text === targetName) {
          return { nameNode: decl.name, declNode: stmt };
        }
      }
    }
  }
  return null;
}

function findMemberInContainer(ts, container, memberName) {
  if (ts.isClassDeclaration(container) || ts.isClassExpression(container)) {
    for (const member of container.members) {
      if (member.name && getPropertyNameText(ts, member.name) === memberName) {
        return { nameNode: member.name, declNode: member };
      }
      if (ts.isConstructorDeclaration(member)) {
        for (const param of member.parameters) {
          if (ts.isIdentifier(param.name) && param.name.text === memberName) {
            return { nameNode: param.name, declNode: param };
          }
        }
      }
    }
  }
  if (ts.isInterfaceDeclaration(container)) {
    for (const member of container.members) {
      if (member.name && getPropertyNameText(ts, member.name) === memberName) {
        return { nameNode: member.name, declNode: member };
      }
    }
  }
  if (ts.isEnumDeclaration(container)) {
    for (const member of container.members) {
      if (getPropertyNameText(ts, member.name) === memberName) {
        return { nameNode: member.name, declNode: member };
      }
    }
  }
  if (ts.isModuleDeclaration(container) && container.body && ts.isModuleBlock(container.body)) {
    for (const stmt of container.body.statements) {
      if (
        (ts.isFunctionDeclaration(stmt) ||
          ts.isClassDeclaration(stmt) ||
          ts.isInterfaceDeclaration(stmt) ||
          ts.isTypeAliasDeclaration(stmt) ||
          ts.isEnumDeclaration(stmt)) &&
        stmt.name &&
        getPropertyNameText(ts, stmt.name) === memberName
      ) {
        return { nameNode: stmt.name, declNode: stmt };
      }
      if (ts.isVariableStatement(stmt)) {
        for (const decl of stmt.declarationList.declarations) {
          if (ts.isIdentifier(decl.name) && decl.name.text === memberName) {
            return { nameNode: decl.name, declNode: stmt };
          }
        }
      }
    }
  }
  if (ts.isVariableStatement(container)) {
    for (const decl of container.declarationList.declarations) {
      if (decl.initializer && ts.isObjectLiteralExpression(decl.initializer)) {
        for (const prop of decl.initializer.properties) {
          if (prop.name && getPropertyNameText(ts, prop.name) === memberName) {
            return { nameNode: prop.name, declNode: prop };
          }
        }
      }
    }
  }
  return null;
}

function getFunctionLike(ts, declNode, targetName) {
  if (
    ts.isFunctionDeclaration(declNode) ||
    ts.isMethodDeclaration(declNode) ||
    ts.isGetAccessorDeclaration(declNode) ||
    ts.isSetAccessorDeclaration(declNode) ||
    ts.isFunctionExpression(declNode) ||
    ts.isArrowFunction(declNode)
  ) {
    return declNode;
  }
  if (ts.isVariableStatement(declNode)) {
    for (const decl of declNode.declarationList.declarations) {
      if (
        ts.isIdentifier(decl.name) &&
        (!targetName || decl.name.text === targetName) &&
        decl.initializer &&
        (ts.isArrowFunction(decl.initializer) || ts.isFunctionExpression(decl.initializer))
      ) {
        return decl.initializer;
      }
    }
  }
  if (ts.isPropertyDeclaration(declNode) || ts.isPropertyAssignment(declNode)) {
    if (
      declNode.initializer &&
      (ts.isArrowFunction(declNode.initializer) || ts.isFunctionExpression(declNode.initializer))
    ) {
      return declNode.initializer;
    }
  }
  return null;
}

function findLocalInFunction(ts, funcNode, varName) {
  for (const param of funcNode.parameters || []) {
    if (ts.isIdentifier(param.name) && param.name.text === varName) {
      return { nameNode: param.name, declNode: param };
    }
  }
  let found = null;
  function visit(node) {
    if (found) {
      return;
    }
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === varName) {
      found = { nameNode: node.name, declNode: node };
      return;
    }
    if (ts.isFunctionDeclaration(node) && node.name && node.name.text === varName) {
      found = { nameNode: node.name, declNode: node };
      return;
    }
    // Do not descend into nested functions/classes
    if (
      node !== funcNode &&
      (ts.isFunctionDeclaration(node) ||
        ts.isFunctionExpression(node) ||
        ts.isArrowFunction(node) ||
        ts.isClassDeclaration(node) ||
        ts.isClassExpression(node))
    ) {
      return;
    }
    ts.forEachChild(node, visit);
  }
  if (funcNode.body) {
    visit(funcNode.body);
  }
  return found;
}

function findSymbolInSourceFile(ts, sf, symbolSpec) {
  const lineColMatch = /^(\d+):(\d+)$/.exec(symbolSpec.trim());
  if (lineColMatch) {
    const line = Number.parseInt(lineColMatch[1], 10);
    const col = Number.parseInt(lineColMatch[2], 10);
    if (line < 1 || col < 1) {
      return null;
    }
    try {
      const pos = sf.getPositionOfLineAndCharacter(line - 1, col - 1);
      return { pos, declNode: null, isLineCol: true };
    } catch {
      return null;
    }
  }

  let outerSpec = symbolSpec;
  let localName = null;
  if (symbolSpec.includes(":")) {
    const idx = symbolSpec.indexOf(":");
    outerSpec = symbolSpec.slice(0, idx);
    localName = symbolSpec.slice(idx + 1);
  }

  let hit = null;
  if (outerSpec.includes(".")) {
    const [containerName, memberName] = outerSpec.split(".", 2);
    const containerHit = findTopLevelDecl(ts, sf, containerName);
    if (!containerHit) {
      return null;
    }
    hit = findMemberInContainer(ts, containerHit.declNode, memberName);
  } else {
    hit = findTopLevelDecl(ts, sf, outerSpec);
  }

  if (!hit) {
    return null;
  }

  if (localName !== null) {
    const fn = getFunctionLike(ts, hit.declNode, outerSpec.split(".").pop());
    if (!fn) {
      return null;
    }
    const localHit = findLocalInFunction(ts, fn, localName);
    if (!localHit) {
      return null;
    }
    return {
      pos: localHit.nameNode.getStart(sf),
      nameNode: localHit.nameNode,
      declNode: localHit.declNode,
      isLineCol: false,
    };
  }

  return {
    pos: hit.nameNode.getStart(sf),
    nameNode: hit.nameNode,
    declNode: hit.declNode,
    isLineCol: false,
  };
}

function renamedSymbolSpec(symbolSpec, newName) {
  if (/^\d+:\d+$/.test(symbolSpec.trim())) {
    return null;
  }
  if (symbolSpec.includes(":")) {
    const prefix = symbolSpec.slice(0, symbolSpec.indexOf(":") + 1);
    return prefix + newName;
  }
  if (symbolSpec.includes(".")) {
    const prefix = symbolSpec.slice(0, symbolSpec.lastIndexOf(".") + 1);
    return prefix + newName;
  }
  return newName;
}

function defaultFormatOptions() {
  return {
    indentSize: 2,
    tabSize: 2,
    convertTabsToSpaces: true,
    newLineCharacter: "\n",
    insertSpaceAfterCommaDelimiter: true,
    insertSpaceAfterSemicolonInForStatements: true,
    insertSpaceBeforeAndAfterBinaryOperators: true,
    insertSpaceAfterKeywordsInControlFlowStatements: true,
    insertSpaceAfterFunctionKeywordForAnonymousFunctions: false,
    insertSpaceAfterOpeningAndBeforeClosingNonemptyParenthesis: false,
    insertSpaceAfterOpeningAndBeforeClosingNonemptyBrackets: false,
    insertSpaceAfterOpeningAndBeforeClosingNonemptyBraces: true,
    placeOpenBraceOnNewLineForFunctions: false,
    placeOpenBraceOnNewLineForControlBlocks: false,
  };
}

function defaultPreferences() {
  return {
    quotePreference: "auto",
    importModuleSpecifierPreference: "relative",
    allowTextChangesInNewFiles: true,
    providePrefixAndSuffixTextForRename: true,
  };
}

function requireStr(req, key) {
  const val = req[key];
  if (typeof val !== "string" || !val.trim()) {
    throw new Error(`missing required field: ${key}`);
  }
  return val.trim();
}

function resolveTarget(absRoot, relOrAbs) {
  return path.isAbsolute(relOrAbs) ? normPath(relOrAbs) : normPath(path.join(absRoot, relOrAbs));
}

function doRename(ts, project, absRoot, req) {
  const absPath = resolveTarget(absRoot, requireStr(req, "path"));
  const symbol = requireStr(req, "symbol");
  const newName = requireStr(req, "to");

  if (!fs.existsSync(absPath)) {
    throw new Error(`file not found: ${req.path}`);
  }
  if (symbol === newName) {
    return { changed: false, diff: "" };
  }

  const sf = project.getSourceFile(absPath);
  if (!sf) {
    throw new Error(`cannot parse file: ${req.path}`);
  }

  const hit = findSymbolInSourceFile(ts, sf, symbol);
  if (!hit) {
    const targetSpec = renamedSymbolSpec(symbol, newName);
    if (targetSpec && findSymbolInSourceFile(ts, sf, targetSpec)) {
      return { changed: false, diff: "" };
    }
    throw new Error(`symbol '${symbol}' not found in ${req.path}`);
  }

  const locations = project.service.findRenameLocations(absPath, hit.pos, false, false);
  if (!locations || locations.length === 0) {
    throw new Error(`cannot rename symbol '${symbol}' in ${req.path}`);
  }

  const byFile = new Map();
  for (const loc of locations) {
    const norm = normPath(loc.fileName);
    if (!byFile.has(norm)) {
      byFile.set(norm, []);
    }
    byFile.get(norm).push({
      span: loc.textSpan,
      newText: `${loc.prefixText ?? ""}${newName}${loc.suffixText ?? ""}`,
    });
  }

  const fileChanges = [...byFile.entries()].map(([fileName, textChanges]) => ({
    fileName,
    textChanges,
  }));
  project.applyFileTextChanges(fileChanges);
  return project.getChanges();
}

function doMove(ts, project, absRoot, req) {
  const absSrc = resolveTarget(absRoot, requireStr(req, "path"));
  const symbol = requireStr(req, "symbol");
  const absDest = resolveTarget(absRoot, requireStr(req, "to"));

  if (absSrc === absDest) {
    throw new Error(`source and target are the same file: ${req.path}`);
  }
  if (!fs.existsSync(absSrc)) {
    throw new Error(`source file not found: ${req.path}`);
  }

  const srcSf = project.getSourceFile(absSrc);
  if (!srcSf) {
    throw new Error(`cannot parse source file: ${req.path}`);
  }
  const srcHit = findSymbolInSourceFile(ts, srcSf, symbol);

  const destExists = fs.existsSync(absDest);
  let destHit = null;
  if (destExists) {
    const destSf = project.getSourceFile(absDest);
    if (destSf) {
      destHit = findSymbolInSourceFile(ts, destSf, symbol);
    }
  }

  if (!srcHit) {
    if (destHit) {
      return { changed: false, diff: "" };
    }
    throw new Error(`'${symbol}' is in neither ${req.path} nor ${req.to}`);
  }
  if (destHit) {
    throw new Error(`'${symbol}' already exists in ${req.to}`);
  }

  if (!destExists) {
    project.setFile(absDest, "");
  }

  const span = srcHit.declNode
    ? { pos: srcHit.declNode.getStart(srcSf), end: srcHit.declNode.getEnd() }
    : { pos: srcHit.pos, end: srcHit.pos };

  const prefs = defaultPreferences();
  const refactors = project.service.getApplicableRefactors(
    absSrc,
    span,
    prefs,
    undefined,
    "refactor.move.file",
    true,
  );
  const moveRefactor = refactors.find((r) => r.name === "Move to file");
  if (!moveRefactor || !moveRefactor.actions || moveRefactor.actions.length === 0) {
    throw new Error(`TypeScript 'Move to file' refactor is not applicable to '${symbol}' in ${req.path}`);
  }

  const action = moveRefactor.actions[0];
  const edits = project.service.getEditsForRefactor(
    absSrc,
    defaultFormatOptions(),
    span,
    moveRefactor.name,
    action.name,
    prefs,
    { targetFile: absDest },
  );

  if (!edits || !edits.edits || edits.edits.length === 0) {
    throw new Error(`TypeScript 'Move to file' produced no edits for '${symbol}'`);
  }

  project.applyFileTextChanges(edits.edits);
  return project.getChanges();
}

function doMoveFile(_ts, project, absRoot, req) {
  const absSrc = resolveTarget(absRoot, requireStr(req, "path"));
  const absDest = resolveTarget(absRoot, requireStr(req, "to"));

  if (absSrc === absDest) {
    return { changed: false, diff: "" };
  }

  const srcExists = fs.existsSync(absSrc);
  const destExists = fs.existsSync(absDest);
  if (!srcExists) {
    if (destExists) {
      return { changed: false, diff: "" };
    }
    throw new Error(`source file not found: ${req.path}`);
  }
  if (destExists) {
    throw new Error(`destination file already exists: ${req.to}`);
  }

  const edits = project.service.getEditsForFileRename(
    absSrc,
    absDest,
    defaultFormatOptions(),
    defaultPreferences(),
  );

  // Separate edits targeting absSrc (relative imports inside the moved file)
  // from edits targeting other files.
  const otherEdits = [];
  const srcEdits = [];
  for (const fc of edits || []) {
    if (normPath(fc.fileName) === absSrc) {
      srcEdits.push(fc);
    } else {
      otherEdits.push(fc);
    }
  }

  project.applyFileTextChanges(otherEdits);
  if (srcEdits.length > 0) {
    project.applyFileTextChanges(srcEdits);
  }
  const movedContent = project.readFile(absSrc) ?? "";
  project.setFile(absDest, movedContent);
  project.deleteFile(absSrc);

  return project.getChanges();
}

function resolveExtractRange(sf, req) {
  const text = sf.getFullText();
  const linesSpec = req.lines !== undefined && req.lines !== null ? String(req.lines).trim() : "";
  const expr = req.expr !== undefined && req.expr !== null ? String(req.expr) : "";

  if (!linesSpec && !expr) {
    throw new Error("extract requires 'lines' or 'expr'");
  }

  let start = 0;
  let end = text.length;

  if (linesSpec) {
    const match = /^(\d+)(?:-(\d+))?$/.exec(linesSpec);
    if (!match) {
      throw new Error(`invalid lines spec: '${linesSpec}' (expected 'start-end' or 'line')`);
    }
    const startLine = Number.parseInt(match[1], 10);
    const endLine = match[2] ? Number.parseInt(match[2], 10) : startLine;
    const lineStarts = sf.getLineStarts();
    if (startLine < 1 || endLine < startLine || endLine > lineStarts.length) {
      throw new Error(`line range ${linesSpec} out of bounds (file has ${lineStarts.length} lines)`);
    }
    start = lineStarts[startLine - 1];
    end = endLine < lineStarts.length ? lineStarts[endLine] : text.length;
  }

  if (expr) {
    const slice = text.slice(start, end);
    const idx = slice.indexOf(expr);
    if (idx === -1) {
      throw new Error(`expression '${expr}' not found in specified range`);
    }
    start = start + idx;
    end = start + expr.length;
  } else {
    while (start < end && /\s/.test(text[start])) {
      start++;
    }
    while (end > start && /\s/.test(text[end - 1])) {
      end--;
    }
  }

  if (start >= end) {
    throw new Error("empty extraction range");
  }
  return { pos: start, end };
}

function doExtract(ts, project, absRoot, req) {
  const absPath = resolveTarget(absRoot, requireStr(req, "path"));
  const newName = requireStr(req, "to");

  if (!fs.existsSync(absPath)) {
    throw new Error(`file not found: ${req.path}`);
  }

  const sf = project.getSourceFile(absPath);
  if (!sf) {
    throw new Error(`cannot parse file: ${req.path}`);
  }

  // Idempotency: if the extracted target declaration already exists in the file
  if (findSymbolInSourceFile(ts, sf, newName)) {
    return { changed: false, diff: "" };
  }

  const range = resolveExtractRange(sf, req);
  const prefs = defaultPreferences();
  const refactors = project.service.getApplicableRefactors(
    absPath,
    range,
    prefs,
    undefined,
    "refactor.extract",
  );
  const extractRefactor = refactors.find(
    (r) =>
      r.name === "Extract Symbol" &&
      Array.isArray(r.actions) &&
      r.actions.some((a) => !a.notApplicableReason),
  );
  if (!extractRefactor) {
    throw new Error(`TypeScript 'Extract Symbol' refactor is not applicable to the selected range in ${req.path}`);
  }

  const applicableActions = extractRefactor.actions.filter((a) => !a.notApplicableReason);
  const funcActions = applicableActions.filter((a) => a.name.startsWith("function_scope_"));
  const constActions = applicableActions.filter((a) => a.name.startsWith("constant_scope_"));
  const chosenAction =
    (funcActions.length > 0 ? funcActions[funcActions.length - 1] : null) ||
    (constActions.length > 0 ? constActions[constActions.length - 1] : null) ||
    applicableActions[0];

  const edits = project.service.getEditsForRefactor(
    absPath,
    defaultFormatOptions(),
    range,
    extractRefactor.name,
    chosenAction.name,
    prefs,
  );

  if (!edits || !edits.edits || edits.edits.length === 0) {
    return { changed: false, diff: "" };
  }

  project.applyFileTextChanges(edits.edits);

  if (edits.renameFilename && typeof edits.renameLocation === "number") {
    const renameFile = normPath(edits.renameFilename);
    const locs = project.service.findRenameLocations(
      renameFile,
      edits.renameLocation,
      false,
      false,
    );
    if (locs && locs.length > 0) {
      const byFile = new Map();
      for (const loc of locs) {
        const norm = normPath(loc.fileName);
        if (!byFile.has(norm)) {
          byFile.set(norm, []);
        }
        byFile.get(norm).push({
          span: loc.textSpan,
          newText: `${loc.prefixText ?? ""}${newName}${loc.suffixText ?? ""}`,
        });
      }
      project.applyFileTextChanges(
        [...byFile.entries()].map(([fileName, textChanges]) => ({
          fileName,
          textChanges,
        })),
      );
    }
  }

  return project.getChanges();
}

function doImports(_ts, project, absRoot, req) {
  const absPath = resolveTarget(absRoot, requireStr(req, "path"));
  if (!fs.existsSync(absPath)) {
    throw new Error(`file not found: ${req.path}`);
  }

  const formatOptions = defaultFormatOptions();
  const prefs = defaultPreferences();

  // Add missing imports where unambiguous
  const diagnostics = project.service.getSemanticDiagnostics(absPath);
  const missingImportCodes = new Set([2304, 2552, 2663]);
  const handledPositions = new Set();

  for (const diag of diagnostics) {
    if (!missingImportCodes.has(diag.code) || typeof diag.start !== "number") {
      continue;
    }
    const key = `${diag.start}:${diag.length ?? 0}`;
    if (handledPositions.has(key)) {
      continue;
    }
    handledPositions.add(key);

    const fixes = project.service.getCodeFixesAtPosition(
      absPath,
      diag.start,
      diag.start + (diag.length ?? 0),
      [diag.code],
      formatOptions,
      prefs,
    );
    const importFixes = (fixes || []).filter((f) => f.fixName === "import");
    if (importFixes.length === 1 && importFixes[0].changes) {
      project.applyFileTextChanges(importFixes[0].changes);
    }
  }

  // Organize imports (sort + remove unused)
  const organizeChanges = project.service.organizeImports(
    { type: "file", fileName: absPath },
    formatOptions,
    prefs,
  );
  if (organizeChanges && organizeChanges.length > 0) {
    project.applyFileTextChanges(organizeChanges);
  }

  return project.getChanges();
}

function handleRequest(req) {
  const op = requireStr(req, "op");
  const absRoot = normPath(req.root || process.cwd());
  const check = Boolean(req.check);
  const targetPath = req.path ? resolveTarget(absRoot, String(req.path)) : absRoot;

  const startDirs = [];
  if (req.path) {
    startDirs.push(path.dirname(targetPath));
  }
  startDirs.push(absRoot, process.cwd());

  const ts = requireTypeScript(startDirs);
  const project = new VirtualProject(ts, absRoot, targetPath);

  try {
    let result;
    switch (op) {
      case "rename":
        result = doRename(ts, project, absRoot, req);
        break;
      case "move":
        result = doMove(ts, project, absRoot, req);
        break;
      case "move_file":
        result = doMoveFile(ts, project, absRoot, req);
        break;
      case "extract":
        result = doExtract(ts, project, absRoot, req);
        break;
      case "imports":
        result = doImports(ts, project, absRoot, req);
        break;
      default:
        throw new Error(`unknown op: '${op}'`);
    }

    if (result.changed && !check) {
      project.commit();
    }
    return result;
  } finally {
    project.dispose();
  }
}

async function readStdin() {
  const chunks = [];
  for await (const chunk of process.stdin) {
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString("utf8");
}

async function main() {
  const args = process.argv.slice(2);
  if (args[0] === "--validate") {
    process.exitCode = runValidate(args[1]);
    return;
  }

  try {
    const raw = await readStdin();
    const req = JSON.parse(raw);
    const result = handleRequest(req);
    process.stdout.write(JSON.stringify(result) + "\n");
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    process.stdout.write(JSON.stringify({ error: message }) + "\n");
    process.exitCode = 1;
  }
}

main();
