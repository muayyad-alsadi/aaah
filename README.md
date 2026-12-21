# Aaah Website

Static Hugo website for **Aaah** (AAAH as a Harness — agent harness powered by Ansible automation), built on `hugoplate` and Tailwind CSS v4.

## Local Workflow

```bash
just install   # install npm packages and Hugo modules
just dev       # run live-reloading local dev server
just build     # build production static site into public/
just check     # build and verify zero trackers in public/
just clean     # remove generated build files
```

## Color Palettes

- `data/theme.json` is a symlink to the active palette (`theme-cyan.json` by default).
- Palette B (Ansible Community Cyan): `data/theme-cyan.json`
- Palette A (Design System Blue): `data/theme-blue.json`

Switch palettes with:

```bash
ln -sf theme-blue.json data/theme.json
ln -sf theme-cyan.json data/theme.json
```
