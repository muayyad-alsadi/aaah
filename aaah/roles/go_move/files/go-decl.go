//go:build ignore

// go-decl prints, deletes, or moves one top-level function or method of a Go file,
// with its doc comment, using the Go AST.
//
//	go-decl NAME FILE
//	go-decl --delete --apply|--check NAME FILE
//	go-decl --move --apply|--check NAME SRC DEST
//
// NAME is a function, such as copyLoop, or Type.Method for a method,
// such as Tree.WriteAt.
package main

import (
	"bytes"
	"fmt"
	"go/ast"
	"go/format"
	"go/parser"
	"go/token"
	"io"
	"os"
	"path"
	"path/filepath"
	"strconv"
	"strings"
)

func main() {
	if err := run(os.Args[1:], os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, "go-decl:", err)
		os.Exit(1)
	}
}

func run(args []string, out io.Writer) error {
	if len(args) == 5 && args[0] == "--move" && (args[1] == "--apply" || args[1] == "--check") {
		return moveDecl(args[2], args[3], args[4], args[1] == "--apply", out)
	}
	if len(args) == 4 && args[0] == "--delete" && (args[1] == "--apply" || args[1] == "--check") {
		return deleteDecl(args[2], args[3], args[1] == "--apply", out)
	}
	if len(args) != 2 {
		return fmt.Errorf("usage: go-decl [--delete|--move --apply|--check] NAME FILE [DEST]")
	}
	src, start, end, found, err := locate(args[0], args[1])
	if err != nil || !found {
		return err
	}
	_, err = fmt.Fprintf(out, "%s\n", src[start:end])
	return err
}

func parseGo(pathStr string) ([]byte, *token.FileSet, *ast.File, error) {
	src, err := os.ReadFile(pathStr)
	if err != nil {
		return nil, nil, nil, err
	}
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, pathStr, src, parser.ParseComments)
	if err != nil {
		return nil, nil, nil, err
	}
	return src, fset, f, nil
}

func funcSpan(fset *token.FileSet, fn *ast.FuncDecl) (int, int) {
	pos := fn.Pos()
	if fn.Doc != nil {
		pos = fn.Doc.Pos()
	}
	return fset.Position(pos).Offset, fset.Position(fn.End()).Offset
}

func locate(name, pathStr string) (src []byte, start, end int, found bool, err error) {
	src, fset, f, err := parseGo(pathStr)
	if err != nil {
		return nil, 0, 0, false, err
	}
	fn := find(f, name)
	if fn == nil {
		return src, 0, 0, false, nil
	}
	start, end = funcSpan(fset, fn)
	return src, start, end, true, nil
}

func sameFilePath(srcPath, dstPath string) (bool, error) {
	srcAbs, err := filepath.Abs(srcPath)
	if err != nil {
		return false, err
	}
	dstAbs, err := filepath.Abs(dstPath)
	if err != nil {
		return false, err
	}
	if filepath.Clean(srcAbs) == filepath.Clean(dstAbs) {
		return true, nil
	}
	srcInfo, err1 := os.Stat(srcPath)
	dstInfo, err2 := os.Stat(dstPath)
	if err1 == nil && err2 == nil && os.SameFile(srcInfo, dstInfo) {
		return true, nil
	}
	return false, nil
}

func importCandidateNames(imp *ast.ImportSpec) []string {
	if imp.Name != nil {
		if imp.Name.Name == "_" || imp.Name.Name == "." {
			return nil
		}
		return []string{imp.Name.Name}
	}
	rawPath, err := strconv.Unquote(imp.Path.Value)
	if err != nil || rawPath == "" {
		return nil
	}
	base := path.Base(rawPath)
	names := []string{base}
	if strings.HasPrefix(base, "v") && len(base) > 1 {
		allDigits := true
		for i := 1; i < len(base); i++ {
			if base[i] < '0' || base[i] > '9' {
				allDigits = false
				break
			}
		}
		if allDigits {
			parent := path.Base(path.Dir(rawPath))
			if parent != "." && parent != "/" && parent != "" {
				names = append(names, parent)
			}
		}
	}
	return names
}

func collectFieldNames(fl *ast.FieldList, out map[string]bool) {
	if fl == nil {
		return
	}
	for _, field := range fl.List {
		for _, id := range field.Names {
			if id.Name != "" && id.Name != "_" {
				out[id.Name] = true
			}
		}
	}
}

func collectDeclLocals(fn *ast.FuncDecl) map[string]bool {
	locals := map[string]bool{}
	collectFieldNames(fn.Recv, locals)
	collectFieldNames(fn.Type.Params, locals)
	collectFieldNames(fn.Type.Results, locals)
	if fn.Body == nil {
		return locals
	}
	ast.Inspect(fn.Body, func(n ast.Node) bool {
		switch s := n.(type) {
		case *ast.AssignStmt:
			if s.Tok == token.DEFINE {
				for _, lhs := range s.Lhs {
					if id, ok := lhs.(*ast.Ident); ok {
						locals[id.Name] = true
					}
				}
			}
		case *ast.RangeStmt:
			if s.Tok == token.DEFINE {
				for _, e := range []ast.Expr{s.Key, s.Value} {
					if id, ok := e.(*ast.Ident); ok {
						locals[id.Name] = true
					}
				}
			}
		case *ast.ValueSpec:
			for _, id := range s.Names {
				locals[id.Name] = true
			}
		}
		return true
	})
	return locals
}

func usedImportsForDecl(f *ast.File, fn *ast.FuncDecl) []*ast.ImportSpec {
	byIdent := map[string]*ast.ImportSpec{}
	for _, imp := range f.Imports {
		for _, cand := range importCandidateNames(imp) {
			byIdent[cand] = imp
		}
	}
	if len(byIdent) == 0 {
		return nil
	}
	locals := collectDeclLocals(fn)
	used := map[*ast.ImportSpec]bool{}
	ast.Inspect(fn, func(n ast.Node) bool {
		sel, ok := n.(*ast.SelectorExpr)
		if !ok {
			return true
		}
		if id, ok := sel.X.(*ast.Ident); ok && !locals[id.Name] {
			if imp, exists := byIdent[id.Name]; exists {
				used[imp] = true
			}
		}
		return true
	})
	var ordered []*ast.ImportSpec
	seenPath := map[string]bool{}
	for _, imp := range f.Imports {
		if used[imp] && !seenPath[imp.Path.Value] {
			seenPath[imp.Path.Value] = true
			ordered = append(ordered, imp)
		}
	}
	return ordered
}

func formatImportSpec(imp *ast.ImportSpec) string {
	if imp.Name != nil && imp.Name.Name != "" {
		return imp.Name.Name + " " + imp.Path.Value
	}
	return imp.Path.Value
}

func addImportsToGo(src []byte, pathStr string, needed []*ast.ImportSpec) ([]byte, error) {
	if len(needed) == 0 {
		formatted, err := format.Source(src)
		if err != nil {
			return src, nil
		}
		return formatted, nil
	}
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, pathStr, src, parser.ParseComments)
	if err != nil {
		return nil, err
	}
	existing := map[string]bool{}
	for _, imp := range f.Imports {
		existing[imp.Path.Value] = true
	}
	var specLines []string
	for _, imp := range needed {
		if !existing[imp.Path.Value] {
			specLines = append(specLines, formatImportSpec(imp))
		}
	}
	if len(specLines) == 0 {
		formatted, err := format.Source(src)
		if err != nil {
			return src, nil
		}
		return formatted, nil
	}

	var importDecl *ast.GenDecl
	for _, d := range f.Decls {
		gd, ok := d.(*ast.GenDecl)
		if ok && gd.Tok == token.IMPORT {
			importDecl = gd
			break
		}
	}

	var updated []byte
	if importDecl != nil {
		if importDecl.Lparen.IsValid() {
			ins := fset.Position(importDecl.Rparen).Offset
			var block strings.Builder
			for _, ln := range specLines {
				block.WriteString("\t" + ln + "\n")
			}
			updated = make([]byte, 0, len(src)+block.Len())
			updated = append(updated, src[:ins]...)
			updated = append(updated, block.String()...)
			updated = append(updated, src[ins:]...)
		} else {
			sOff := fset.Position(importDecl.Pos()).Offset
			eOff := fset.Position(importDecl.End()).Offset
			var block strings.Builder
			block.WriteString("import (\n")
			for _, sp := range importDecl.Specs {
				if imp, ok := sp.(*ast.ImportSpec); ok {
					block.WriteString("\t" + formatImportSpec(imp) + "\n")
				}
			}
			for _, ln := range specLines {
				block.WriteString("\t" + ln + "\n")
			}
			block.WriteString(")")
			updated = make([]byte, 0, len(src)+block.Len())
			updated = append(updated, src[:sOff]...)
			updated = append(updated, block.String()...)
			updated = append(updated, src[eOff:]...)
		}
	} else {
		ins := fset.Position(f.Name.End()).Offset
		for ins < len(src) && src[ins] != '\n' {
			ins++
		}
		if ins < len(src) && src[ins] == '\n' {
			ins++
		}
		var block strings.Builder
		if len(specLines) == 1 {
			block.WriteString("\nimport " + specLines[0] + "\n")
		} else {
			block.WriteString("\nimport (\n")
			for _, ln := range specLines {
				block.WriteString("\t" + ln + "\n")
			}
			block.WriteString(")\n")
		}
		updated = make([]byte, 0, len(src)+block.Len())
		updated = append(updated, src[:ins]...)
		updated = append(updated, block.String()...)
		updated = append(updated, src[ins:]...)
	}

	formatted, err := format.Source(updated)
	if err != nil {
		return nil, err
	}
	if _, err := parser.ParseFile(token.NewFileSet(), pathStr, formatted, parser.ParseComments); err != nil {
		return nil, err
	}
	return formatted, nil
}

type byteRange struct {
	start int
	end   int
}

func pruneUnusedImports(src []byte, pathStr string) ([]byte, error) {
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, pathStr, src, parser.ParseComments)
	if err != nil {
		return nil, err
	}
	usedIdents := map[string]bool{}
	for _, d := range f.Decls {
		if gd, ok := d.(*ast.GenDecl); ok && gd.Tok == token.IMPORT {
			continue
		}
		ast.Inspect(d, func(n ast.Node) bool {
			if id, ok := n.(*ast.Ident); ok {
				usedIdents[id.Name] = true
			}
			return true
		})
	}

	var cuts []byteRange
	for _, d := range f.Decls {
		gd, ok := d.(*ast.GenDecl)
		if !ok || gd.Tok != token.IMPORT {
			continue
		}
		var dropSpecs []*ast.ImportSpec
		for _, sp := range gd.Specs {
			imp, ok := sp.(*ast.ImportSpec)
			if !ok {
				continue
			}
			cands := importCandidateNames(imp)
			if len(cands) == 0 {
				continue
			}
			isUsed := false
			for _, c := range cands {
				if usedIdents[c] {
					isUsed = true
					break
				}
			}
			if !isUsed {
				dropSpecs = append(dropSpecs, imp)
			}
		}
		if len(dropSpecs) == 0 {
			continue
		}
		if len(dropSpecs) == len(gd.Specs) {
			sOff := fset.Position(gd.Pos()).Offset
			eOff := fset.Position(gd.End()).Offset
			if eOff < len(src) && src[eOff] == '\n' {
				eOff++
			}
			cuts = append(cuts, byteRange{sOff, eOff})
		} else {
			for _, imp := range dropSpecs {
				sOff := fset.Position(imp.Pos()).Offset
				eOff := fset.Position(imp.End()).Offset
				for sOff > 0 && (src[sOff-1] == ' ' || src[sOff-1] == '\t') {
					sOff--
				}
				if eOff < len(src) && src[eOff] == '\n' {
					eOff++
				}
				cuts = append(cuts, byteRange{sOff, eOff})
			}
		}
	}
	if len(cuts) == 0 {
		return src, nil
	}
	// Apply cuts in reverse order.
	out := make([]byte, len(src))
	copy(out, src)
	for i := len(cuts) - 1; i >= 0; i-- {
		c := cuts[i]
		out = append(out[:c.start], out[c.end:]...)
	}
	formatted, err := format.Source(out)
	if err != nil {
		return nil, err
	}
	if _, err := parser.ParseFile(token.NewFileSet(), pathStr, formatted, parser.ParseComments); err != nil {
		return nil, err
	}
	return formatted, nil
}

func moveDecl(name, srcPath, dstPath string, apply bool, out io.Writer) error {
	if srcPath == "" || dstPath == "" || name == "" {
		return fmt.Errorf("go_move requires go_func, go_src, and go_dest")
	}
	same, err := sameFilePath(srcPath, dstPath)
	if err != nil {
		return err
	}
	if same {
		return fmt.Errorf("%s and %s must be different files", srcPath, dstPath)
	}
	srcBytes, srcFset, srcFile, err := parseGo(srcPath)
	if err != nil {
		return err
	}
	srcFn := find(srcFile, name)

	var dstBytes []byte
	var dstFset *token.FileSet
	var dstFile *ast.File
	var dstFn *ast.FuncDecl
	if _, statErr := os.Stat(dstPath); statErr == nil {
		dstBytes, dstFset, dstFile, err = parseGo(dstPath)
		if err != nil {
			return err
		}
		dstFn = find(dstFile, name)
	} else if !os.IsNotExist(statErr) {
		return statErr
	}

	if srcFn == nil {
		if dstFn != nil {
			_, err = fmt.Fprintln(out, "ok")
			return err
		}
		return fmt.Errorf("%s is in neither %s nor %s", name, srcPath, dstPath)
	}

	srcStart, srcEnd := funcSpan(srcFset, srcFn)
	declBytes := srcBytes[srcStart:srcEnd]
	if dstFn != nil {
		dStart, dEnd := funcSpan(dstFset, dstFn)
		if !bytes.Equal(bytes.TrimSpace(declBytes), bytes.TrimSpace(dstBytes[dStart:dEnd])) {
			return fmt.Errorf("%s already exists in %s with a different body", name, dstPath)
		}
	}

	if !apply {
		_, err = fmt.Fprintln(out, "changed")
		return err
	}

	neededImports := usedImportsForDecl(srcFile, srcFn)
	var baseDst []byte
	if dstBytes == nil {
		if err := os.MkdirAll(filepath.Dir(dstPath), 0o755); err != nil {
			return err
		}
		baseDst = []byte(fmt.Sprintf("package %s\n\n%s\n", srcFile.Name.Name, strings.TrimSpace(string(declBytes))))
	} else if dstFn == nil {
		trimmed := bytes.TrimRight(dstBytes, "\r\n")
		baseDst = make([]byte, 0, len(trimmed)+len(declBytes)+4)
		baseDst = append(baseDst, trimmed...)
		baseDst = append(baseDst, []byte("\n\n")...)
		baseDst = append(baseDst, bytes.TrimSpace(declBytes)...)
		baseDst = append(baseDst, '\n')
	} else {
		baseDst = dstBytes
	}

	finalDst, err := addImportsToGo(baseDst, dstPath, neededImports)
	if err != nil {
		return err
	}
	if err := writeAtomic(dstPath, finalDst); err != nil {
		return err
	}

	updatedSrc := cutRange(srcBytes, srcStart, srcEnd)
	finalSrc, err := pruneUnusedImports(updatedSrc, srcPath)
	if err != nil {
		return err
	}
	if err := writeAtomic(srcPath, finalSrc); err != nil {
		return err
	}

	_, err = fmt.Fprintln(out, "changed")
	return err
}

func deleteDecl(name, path string, apply bool, out io.Writer) error {
	src, start, end, found, err := locate(name, path)
	if err != nil {
		return err
	}
	if !found {
		return fmt.Errorf("%s not found in %s", name, path)
	}
	updated := cutRange(src, start, end)
	if _, err := parser.ParseFile(token.NewFileSet(), path, updated, parser.ParseComments); err != nil {
		return fmt.Errorf("result does not parse: %w", err)
	}
	if apply {
		if err := writeAtomic(path, updated); err != nil {
			return err
		}
	}
	_, err = fmt.Fprintln(out, "changed")
	return err
}

func cutRange(src []byte, start, end int) []byte {
	if start > 0 && src[start-1] == '\n' {
		hasBlankBefore := start >= 2 && src[start-2] == '\n'
		if end < len(src) && src[end] == '\n' {
			if hasBlankBefore {
				start--
			}
			end++
		} else {
			start--
		}
	} else if end < len(src) && src[end] == '\n' {
		end++
	}
	out := make([]byte, 0, len(src)-(end-start))
	out = append(out, src[:start]...)
	out = append(out, src[end:]...)
	return out
}

func writeAtomic(path string, data []byte) error {
	realPath, err := filepath.EvalSymlinks(path)
	if err != nil {
		realPath = path
	}
	perm := os.FileMode(0o644)
	if info, err := os.Stat(realPath); err == nil {
		perm = info.Mode().Perm()
	} else if !os.IsNotExist(err) {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(realPath), ".go-decl-*")
	if err != nil {
		return err
	}
	tmp := f.Name()
	ok := false
	defer func() {
		if !ok {
			os.Remove(tmp)
		}
	}()
	if _, err := f.Write(data); err != nil {
		f.Close()
		return err
	}
	if err := f.Chmod(perm); err != nil {
		f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmp, realPath); err != nil {
		return err
	}
	ok = true
	return nil
}

// find returns the first function or method named name, or nil.
func find(f *ast.File, name string) *ast.FuncDecl {
	for _, d := range f.Decls {
		fn, ok := d.(*ast.FuncDecl)
		if ok && declName(fn) == name {
			return fn
		}
	}
	return nil
}

func unwrapParen(e ast.Expr) ast.Expr {
	for {
		p, ok := e.(*ast.ParenExpr)
		if !ok {
			return e
		}
		e = p.X
	}
}

// declName is "Name" for a function and "Type.Name" for a method.
func declName(fn *ast.FuncDecl) string {
	if fn.Recv == nil || len(fn.Recv.List) == 0 {
		return fn.Name.Name
	}
	t := unwrapParen(fn.Recv.List[0].Type)
	if s, ok := t.(*ast.StarExpr); ok {
		t = unwrapParen(s.X)
	}
	switch x := t.(type) {
	case *ast.IndexExpr:
		t = unwrapParen(x.X)
	case *ast.IndexListExpr:
		t = unwrapParen(x.X)
	}
	if id, ok := t.(*ast.Ident); ok {
		return id.Name + "." + fn.Name.Name
	}
	return fn.Name.Name
}
