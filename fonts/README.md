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
| `NotoSansSC-Regular.ttf` | CJK fallback — `pdf_text()` wraps CJK runs in this face |

**Why not the official "Noto Sans CJK"?** It ships as CFF/OpenType (`.otf`/`.ttc`),
which ReportLab cannot embed (it requires TrueType `glyf` outlines). The bundled
`NotoSansSC-Regular.ttf` is a static Regular instance generated from Google's
variable `NotoSansSC[wght].ttf` via `fonttools`, which is TrueType and embeds fine.
ReportLab subsets fonts on embed, so generated PDFs stay small despite the ~10 MB
source file.

## Licensing

Noto fonts are licensed under the SIL Open Font License, Version 1.1 (see
`OFL.txt`). Copyright the Noto Project Authors (https://github.com/notofonts).
Sources: https://github.com/notofonts/notofonts.github.io (Noto Sans) and
https://github.com/notofonts/noto-cjk (Noto Sans SC).
