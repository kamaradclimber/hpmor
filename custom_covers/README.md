# HPMOR French 2nd edition — Lulu print covers

Wrap covers (back + spine + front) generated with `make_covers.py`, matching the
style of the book 3 cover (`65ykvqk_cover.pdf`, extracted from Lulu).

Requirements:
- `fonts`: `Harry P` (`/usr/share/fonts/TTF/HarryP-MVZ6w.ttf`) for titles/spine
  number and `DejaVu Sans` for the author name.
- Python 3 with Pillow and numpy.

Geometry follows the current Lulu template: trim 4.25 × 6.875 in, 0.125 in
bleed, spine width `0.06 + pages × 0.002252` in (rounded to 0.001 in), height
7.125 in. The generator writes a single-page 300 dpi PDF with an exact MediaBox.

Artwork in `art/`:
- `stars.png` — reusable starfield generated from the book 3 cover
- `hands.png` — clapping hands cut out from the book 3 cover (books 5–6 back)
- `smiley.png` — book 4 back cover
- `hermione.png` — book 4 front cover
- `grave.png` — book 5 front cover (Potter grave)
- `crossed_wands_1_aura_subtle_alpha_clean.png` — book 6 back cover
- `wand_deatheaters_1_square_rope_alpha_clean.png` — book 6 front cover

Build commands:

```bash
# Book 4 (built before the bleed-aware template geometry was applied)
python3 make_covers.py --book 4 --pages 636 \
  --title "Hermione Granger" --subtitle "l'Appel du Phoenix" \
  --back art/smiley.png --front art/hermione.png \
  --out hpmor-4-cover.pdf --preview hpmor-4-cover-preview.png

# Book 5 (tomb lifted 8 pt above the trim bottom so it is not cut by the bleed)
python3 make_covers.py --book 5 --pages 366 \
  --title "Harry Potter" --subtitle "et le Dernier Ennemi" \
  --back art/hands.png --front art/grave.png --front-gap 8 \
  --out hpmor-5-cover.pdf --preview hpmor-5-cover-preview.png

# Book 6
python3 make_covers.py --book 6 --pages 519 \
  --title "Harry Potter" --subtitle "et la Pierre Philosophale" \
  --back art/crossed_wands_1_aura_subtle_alpha_clean.png \
  --back-quote "Et si le monde ou sa magie disparaissent, nous nous en occuperons ensemble." \
  --front art/wand_deatheaters_1_square_rope_alpha_clean.png \
  --out hpmor-6-cover.pdf --preview hpmor-6-cover-preview.png
```
