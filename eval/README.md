# Evaluation set for the photo reader

Measures how well the vision model reads price tags, so a prompt or model change can be judged on
numbers instead of impressions (see AGENTS.md: "never edit a released prompt in place").

**No photos are committed here.** The set must be made of real Uzbek price tags, shelf labels
and promo banners; add them to `eval/cases/` (or any folder) yourself.

## Folder format

One case = two files with the same name in the same folder:

```
eval/cases/
  idea-washer-001.jpg                 the photo (jpg, jpeg, png or webp)
  idea-washer-001.expected.json       what a correct reading looks like
  usd-tag-002.png
  usd-tag-002.expected.json
  _template.expected.json             ignored (starts with "_")
```

`<name>.expected.json` (every field optional):

| Field | Meaning |
|-------|---------|
| `is_promotion_image` | `false` for photos without a price (people, receipts, scenery). Default `true` |
| `site_code` | `idea`, `alifshop`, `openshop` ... (the crawler's site code), `null` if the store is not tracked |
| `brand`, `model` | as printed; case, spaces, `-` `/` `.` are ignored when comparing |
| `old_price`, `new_price` | the crossed-out and the current price as a **string**, cents kept: `"29.99"` |
| `discount_percent` | the printed percent without the sign, `"40"` |
| `currency` | ISO 4217: `UZS`, `USD` ... |
| `promotion_start_date` | `YYYY-MM-DD` printed on the label, `null` if none is printed |
| `notes` | free text for you (ignored) |

Rules: a field you leave out is **not scored**. A field set to `null` means "the label shows no
such value, the model must not report one": reporting it anyway counts as a **hallucination**
(the service's principle is never to guess). Prices are compared as exact decimals, so
`29.99` and `2999` are different.

## Running

```bash
uv run hisba-ai evaluate eval/cases                       # real model, uses your API key / quota
uv run hisba-ai evaluate eval/cases --delay 4             # space calls out on the Gemini free tier
uv run hisba-ai evaluate eval/cases --out eval/run.json   # also write the full per-case JSON
uv run hisba-ai evaluate eval/cases --min-accuracy 0.9    # exit code 1 below 90% (for CI)
```

It uses the same pipeline as `/v1/checks/photo` up to the model (image preprocessing, the
configured provider and fallback, the current prompt), so set the provider the same way
(`HISBA_LLM__PROVIDER`, keys in `.env` or the environment). hisba-main is not needed.

The report shows case accuracy, accuracy per field, hallucinated values, extraction failures,
the model and prompt version that produced the numbers, and the average confidence when the
reading was right vs wrong (if confidence is not lower when wrong, `needsReview` cannot be
trusted). Compare runs by keeping the `--out` files.

Keep the photos in git only if you have the right to; the folder can also live outside the repo
(`uv run hisba-ai evaluate ~/hisba-photos`).
