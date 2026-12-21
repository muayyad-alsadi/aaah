# Aaah Website Design System

## Brand Identity

- **Name:** `Aaah` — recursive acronym for **AAAH as a Harness**.
- **Tagline:** Agent harness powered by Ansible automation.
- **Wordmark Logo:** Uppercase `A`, two stacked lowercase `a`s (one directly on top of the other), and lowercase `h` inside a cyan curly-brace speech bubble (derived from `aaah-logo.jpg`).
  - Light mode: [assets/images/logo.png](assets/images/logo.png)
  - Dark mode: [assets/images/logo-dark.png](assets/images/logo-dark.png)

## Active Palette — Palette B: Ansible Community Cyan (`data/theme-cyan.json`)

Used across official Ansible Community spaces. Stored in [data/theme-cyan.json](data/theme-cyan.json) and linked by `data/theme.json -> theme-cyan.json`.

| Role | Name | Hex |
| --- | --- | --- |
| Cyan Highlight | Cyan Highlight | `#9FE2E4` |
| Primary Accent | Community Cyan | `#5BBDBF` |
| Deep Primary | Deep Teal Shadow | `#2B8A8C` |
| Light Surface | Crisp White | `#FFFFFF` |
| Light Text | Slate Text | `#1E293B` |
| Dark Surface | Obsidian Dark Background | `#0D1314` |

## Alternative Palette — Palette A: Design System Blue (`data/theme-blue.json`)

Extracted from the Ansible upstream design system style guide. Stored in [data/theme-blue.json](data/theme-blue.json).

- **Neutrals:** White `#FFFFFF`, Grey Highlight `#797878`, Grey `#363636`, Grey Shadow `#333233`, Black `#000000`
- **Blues:** Blue Highlight `#ABD9F3`, Blue `#4A8BC9`, Blue Shadow `#1569B5`
- **Accents:** Yellow Highlight `#F8EBA7`, Yellow `#FDBA48`, Pink `#F7BDC0`, Pink Shadow `#DE8F98`, Pink Accent `#F15A54`, Brown Outline `#441E0D`

To switch palettes:

```bash
ln -sf theme-blue.json data/theme.json   # Palette A (Blue)
ln -sf theme-cyan.json data/theme.json   # Palette B (Cyan, default)
just dev
```

## Typography

- **UI & Headings:** `Plus Jakarta Sans` (400, 600, 700, 800) via jsDelivr Fontsource.
- **Code & Terminal:** System monospace stack (`ui-monospace`, `SFMono-Regular`, `Menlo`, `Consolas`, `monospace`).
