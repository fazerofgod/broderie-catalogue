# Prompt for Lovable

Paste everything between the lines into Lovable after uploading the zip.

---

I uploaded the source of **Broderie Catalogue**, a macOS desktop app written in **Python / PySide6 (Qt)**. It catalogues machine-embroidery patterns (Bernina .EXP and other formats), manages thread spools, and sends designs to a Bernina machine through a Wi-Fi USB key. **The Python code is read-only reference: do not try to run or port it.**

**Goal:** build a **clickable React + Vite + TypeScript + Tailwind + shadcn/ui prototype** of a complete UI redesign, with mock data only. Use `docs/lovable/mock-data.ts` for types and sample data. Desktop window layout, **1280×800 minimum**, no mobile layout. No backend, no real API calls.

**Read `docs/lovable/BRIEF.md` first**: it has the full screen inventory, states, business rules and token table. It is the source of truth (it is in French; produce English-friendly code and UI via the dictionaries below).

**Art direction "Craft & Precision Studio":** light, calm, young, airy, macOS/Apple HIG feel; Eagle/FontBase-style roomy grid with quick filters and a non-blocking right inspector; GitLab Pajamas/Stripe-grade status badges and settings panels. Pattern thumbnails and thread swatches are the visual priority; everything else stays quiet. Transitions 100-200 ms (transform/opacity), respect `prefers-reduced-motion`. Targets >= 30 px, `tabular-nums`, visible focus.

**Deliver:**
1. **Logo** (needle/thread/hoop idea, readable 16-1024 px, light/dark SVG), **splash** (logo + name + discreet translated loading status, <= 1.5 s, fades out, never blocking), line-art **empty-state illustrations** (currentColor).
2. **Design system + `/styleguide` page** showing every component and state (buttons, toggles, segmented controls, dropdowns, search, active filter pills, badges, sliding-bar tabs, cards, tables, toasts, banners, dialogs).
3. **Two themes** as CSS variables `[data-theme="jour"|"nuit"]` mapped in Tailwind; modes jour (default) / nuit / auto (prefers-color-scheme). Exact values (day | night):
   - bg `#F8F9FA` | `#16181D`; card `#FFFFFF` | `#1E2028`; panel `#F2F3F5` | `#1A1C23`; bars `#F2F3F5` | `#1A1C23`; header `#F8F9FA` | `#1E2028`
   - popover `#FFFFFF` | `#23262F`; input `#FFFFFF` | `#16181D`
   - border `#E5E7EB` | `rgba(255,255,255,0.08)`; border-strong `#D1D5DB` | `#3A3D46`
   - text `#1d1d1f` | `#e8e9ec`; text2 `#5c6169` | `#a3a8b1`; accent/focus `#0f6e6b` | `#48b8b1`
   - danger `#b42318` | `#f2837a`; success `#166534` | `#5fd38a`; warning `#8a4b08` | `#e8b44a`; heart `#d6264a` | `#ff7a8c`
   - Full list in BRIEF.md section 5. Never pure `#000000`; text contrast >= 4.5:1, controls >= 3:1.
   - **Thumbnail surface is theme-independent:** paper `#f4f4f6` (day) / `#e6e6e2` (night), `#3b3d42` behind light threads; thread swatches always get a thin neutral outline. PDF export is always on white.
   - Theme names: "Daylight Studio" / "Soft Night Studio" / "System".
4. **FR/EN i18n:** `src/i18n/fr.ts` + `en.ts`, stable hierarchical keys (`nav.library`, `key.status.offline`), `{n}`/`{name}` interpolation, one/other plurals, `useT()` hook, **zero hard-coded strings**. Settings > General has Theme (3 options) and Language (Automatic (system) / Français / English) selectors, persisted in localStorage (`theme_mode`: auto|jour|nuit, `ui_language`: auto|fr|en), switching **instantly** everywhere including the splash. Seed English from `docs/lovable/seed-i18n.md`; allow +30 % text length.
5. **Every screen**, all reachable by click: 3-column main window (collapsible/reorderable sidebar with library switcher and machine card; grid/list/folders/spools/key-contents center; filter bar; status bar; swatch drawer); right inspector tabs Properties | Favorites | USB Key | Activity (with badge, sliding bar); pattern card states; single/multi selection editing; Activity (to-embroider list, queue, recent sends with all statuses, embroidery log); USB key states (unconfigured/unknown/online/busy/offline) + actions + firmware banner + drop zone + key content page; **the key's physical 160x80 screen** (red DO NOT REMOVE, green READY FOR THE MACHINE, NO SD, UPDATING, THIS KEY) and its safe-to-eject echo as a status indicator in the USB Key tab; energy presets; spools + color chart + shopping list; 4-step Send dialog; large preview; duplicates; similar designs; Sorting overlay; PDF export (workshop sheet, shopping list); Settings window (all sections + search); onboarding; key setup wizard (BOOT step); update/dependency dialogs; toasts.
6. **Business rules preserved** (BRIEF.md section 8): selection 0/1/n, AND/OR filter logic, only EXP is sendable ("To convert" badge, not an alert), one send at a time, ASCII <= 32 chars `.EXP` names with overwrite confirmation, never "remove" during a send, "Ready for the machine" 30 s, simulation marking, thread length = stitched length x 1.2, cannot remove the last library, removing a folder never deletes files, "Erase the key" confirmation.
7. **No removed feature, no invented backend.** Every new label exists in both fr and en.

**Return:** `tokens.json` (both themes), logo SVGs (light/dark) + 1024 icon, illustration SVGs, `/styleguide`, a screenshot per screen.

**Work in iterations; stop after each for my review:**
1. Tokens + styleguide + logo + splash
2. Main window (sidebar, grid, filter bar, status bar)
3. Inspector, Activity, USB Key (+ device screen)
4. Dialogs (Send, preview, duplicates, onboarding, wizard) and Settings
5. i18n audit (no hard-coded strings, fr/en parity, +30 % length check)

---

## Comment l'utiliser
1. Générer le zip : `packaging/make_lovable_zip.sh` (voir `MANIFEST.md`), puis le téléverser dans un nouveau projet Lovable.
2. Coller le bloc ci-dessus (entre les deux `---`) comme premier message.
3. Avancer **une itération à la fois** ; valider avant de passer à la suivante.
4. À la fin : récupérer `tokens.json`, les SVG et les captures pour la transposition manuelle vers `ui/theme/tokens.py` et le QSS.
5. Le prototype est un guide visuel, pas du code à intégrer : ne pas coller le React dans l'app Qt.
