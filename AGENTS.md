# Rules for Agents in Aaah Website

The key words MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are used as in RFC 2119 and RFC 8174. When you depart from a SHOULD, explain why in the pull request.

## Agent Language

- You MUST write in ASD-STE100 Simplified Technical English. Use short sentences.
- You MUST write for readers who use English as a second language.
- You MUST write clearly, as one human talking to another human.

## Tooling and Workflow

- Assume `just`, `hugo`, `node`, `npm`, and `go` are installed on the host and in `PATH`.
- You MUST ask the user before introducing any new dependency (npm package, Hugo module, Go module, or external tool).
- You MUST run project operations through `just` commands (for example: `just install`, `just dev`, `just build`, `just check`, `just clean`).
- You MUST run `just check` before finishing any task that changes templates, configuration, assets, or content.
- You MUST NOT commit generated files (`public/`, `resources/`, `node_modules/`, `hugo_stats.json`, `.hugo_build.lock`).

### Where a change goes

- Page text goes in `content/english/`.
- Images go in `assets/images/`. The header logo files are `logo.png` and `logo-dark.png` (derived from `aaah-logo.jpg`). Their paths are `logo` and `logo_darkmode` in `config/_default/params.toml`.
- Tailwind colors live in `data/theme-cyan.json` (Palette B: Ansible Community Cyan) and `data/theme-blue.json` (Palette A: Blue-Focused). `data/theme.json` is a symlink to the active palette (`theme-cyan.json` by default). Project CSS goes in `assets/css/custom.css`.
- Templates go in root `layouts/`, at the same path as the theme file. Leave `themes/hugoplate/` unchanged.
- Menus and site settings go in `config/_default/`. UI strings go in `i18n/`. Files copied as-is go in `static/`.

### Command sequence

1. Run `just install` on a new checkout, and again when dependencies change.
2. Edit the file named above.
3. When you change `data/theme.json` or a signature component, update [DESIGN.md](DESIGN.md) in the same change.
4. Run `just dev` and look at the page.
5. Run `just check` before you finish.

`just dev`, `just build`, and `just check` run the theme generator. Do not run it as a separate step.

## Architecture and Hosting

- The website MUST build as a static site in `public/` with no backend dependency.
- You SHOULD place project-specific template changes in root `layouts/` instead of editing `themes/hugoplate/` directly.
- You MUST place project images in `assets/images/` so Hugo can process and optimize them.

## Theme, Privacy, and Security

- The website SHOULD support dark mode and light mode.
- The default color theme MUST follow the system preference (`prefers-color-scheme`).
- The theme switcher MUST NOT use cookies, `localStorage`, or `sessionStorage`.
- You MUST NOT ship any tracker, analytics script, or ad script, even if a theme or module pulls it in.
- You MUST NOT add a third-party embed (for example, a video player or a comment widget) unless the user asks for it.
- Static files from a public CDN are allowed. Follow the rules in "External CDNs" below.

## External CDNs

You MAY load static files (fonts, CSS, JavaScript libraries) from a well-known, public, reputable CDN. You SHOULD prefer a CDN over self-hosting or mirroring the same files in this repository.

- You MUST keep the number of CDN domains as small as possible. Before you add a domain, check the registry below.
- You MUST NOT add a CDN or a new domain in silence.
- You MUST add each approved domain to the registry below in the same change.
- You MUST pin an exact version in the URL. You MUST NOT use `@latest` or a floating tag.
- A CDN sees the visitor's IP address. You MUST keep the Privacy Policy page (`content/english/pages/privacy-policy.md`) accurate when you add a domain.

### CDN Registry

| Domain | Provider | Used for | Added |
| --- | --- | --- | --- |
| `cdn.jsdelivr.net` | jsDelivr | `@fontsource/plus-jakarta-sans@5.3.0` Latin WOFF2 font files | 2026-12-21 |
