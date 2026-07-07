# Bundled PDF fonts

These Unicode TrueType fonts are registered by `common.register_fonts()` and used
by `tailor.py` / `cover_letter.py` to render PDFs. They're bundled (rather than
relying on system fonts) so PDFs render identically for everyone using this repo,
and because ReportLab's built-in fonts have **no CJK glyphs** — without these,
Chinese/Japanese/Korean text renders blank.

| File | Role |
| --- | --- |
| `NotoSans-Regular.ttf` | Latin body text |
| `NotoSans-Bold.ttf` | Latin bold (name, headings, job titles) |
| `NotoSansTC-Regular.ttf` | CJK fallback — `pdf_text()` wraps CJK runs in this face |
| `NotoSansTC-Bold.ttf` | CJK bold (name, headings, job titles) |

Chinese uses **Noto Sans TC (Traditional Chinese)** so glyphs render in
traditional forms. The generators' system prompts also instruct Claude to write
Chinese in Traditional characters (繁體中文) rather than Simplified.

**Why not the official "Noto Sans CJK"?** It ships as CFF/OpenType (`.otf`/`.ttc`),
which ReportLab cannot embed (it requires TrueType `glyf` outlines). The bundled
`NotoSansTC-*.ttf` files are static Regular/Bold instances generated from Google's
variable `NotoSansTC[wght].ttf` via `fonttools`, which is TrueType and embeds fine.
ReportLab subsets fonts on embed, so generated PDFs stay small despite the ~11 MB
source files.

## Licensing

Noto fonts are licensed under the SIL Open Font License, Version 1.1 (see
`OFL.txt`). Copyright the Noto Project Authors (https://github.com/notofonts).
Sources: https://github.com/notofonts/notofonts.github.io (Noto Sans) and
https://github.com/notofonts/noto-cjk (Noto Sans TC).
