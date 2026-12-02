# AGENTS.md

Guide for AI agents and developers working on `hisba-ai`. Read this before changing code.

## What this service does

A shopper sees a promotion ("-40%: 5 000 000 → 3 000 000"), photographs the label or scans its
QR code, and asks whether the promotion is honest. The rule being checked: **the advertised
"before" price must not exceed the lowest price of the 30 days before the promotion started**
(some product categories are exempt).

```
Photo ──► preprocess ──► QR/barcode? ──► vision model (prices on the label) ─┐
QR text (shelf label) ──────────────────────────────────────────────────────┤
Manual (chosen candidate / corrected prices) ───────────────────────────────┤
                                                                             ▼
                        hisba-main: find product ──► price history (120 days)
                                                                             ▼
                        PromotionAnalyzer ──► rules ──► VerdictPolicy ──► report (uz)
```

**Principle: the model reads, code decides.** The vision model only transcribes the label into
a `PromotionClaim`. Every legal check is deterministic code over the price history that
hisba-main stores. An LLM never decides whether a promotion is legal.

**Cost principle: no AI when a code exists.** A QR scan costs zero model calls. A photo costs
one vision call: by default `gemini-3.5-flash-lite` on the **free tier** (daily quota), or
`claude-haiku-5-5` (paid, ~$0.0004 per photo) with `HISBA_LLM__PROVIDER=anthropic`. The report
text comes from templates, not from a model.

### Responsibility split

| Service | Owns |
|---------|------|
| **hisba-crawler** | Crawling sites daily, publishing products and prices to Kafka. |
| **hisba-main** | Products, the price history, product search/matching. **The single source of truth for prices.** |
| **hisba-ai** (this repo) | Reading photos/codes into a claim, applying the rules, wording the verdict. **Stateless: no database, no Kafka.** It never talks to the crawler or to a database directly. |

## Commands

```bash
uv sync                                  # install deps (Python 3.12, uv)
uv run pytest                            # tests
uv run ruff check . && uv run ruff format --check .
uv run mypy src tests                    # strict mode
uv run hisba-ai serve                    # API, Swagger at http://localhost:8082/docs
uv run hisba-ai check photo.jpg          # one photo -> JSON report (real hisba-main + model)
uv run hisba-ai evaluate eval/cases      # score the vision model on labeled photos (eval/README.md)
```

**All four checks (pytest, ruff check, ruff format --check, mypy) must pass before a change is done.**

Photo checks need a key for the chosen provider: `HISBA_LLM__GEMINI__API_KEY` (or the plain
`GEMINI_API_KEY` / `GOOGLE_API_KEY` env var) for Gemini, `HISBA_LLM__ANTHROPIC__API_KEY` (or
`ANTHROPIC_API_KEY`) for Claude. Plain provider env vars are read from the process environment
only, not from `.env`. **Without a key the service still starts**: the photo endpoint answers 502
`extraction_failed` (unless the label has a QR), QR and manual checks work normally. The shared
`docker-compose.yml` lives one level up; this repo ships only its `Dockerfile`.

## Architecture rules (non-negotiable)

1. **Dependencies point inward only:** `entrypoints → infrastructure → application → domain`.
   - `domain/` imports nothing outside itself (no pydantic, httpx, anthropic, PIL).
   - `application/` imports only `domain/`.
   - Concrete classes are chosen **only** in `entrypoints/container.py` (composition root).
2. **Rules are pure.** A rule reads a `RuleContext` and returns a `RuleResult` with structured
   `facts`. No I/O, no clock, **no user-facing text** (wording lives in the report writer).
3. **Facts are computed once.** `PromotionAnalyzer` derives the promotion start, the 30-day
   window and the reference (lowest) price; rules only read that analysis.
4. **The verdict precedence lives only in `VerdictPolicy`.** Rules never decide the verdict.
5. **Money is `Decimal`, never `float`.** Prices from the model are strings parsed by
   `domain.money.parse_money`; JSON money from hisba-main is parsed straight into `Decimal`
   (`model_validate_json`); money in API responses is a decimal string. Compare with
   `Decimal.compare`, not `==` on mixed exponents.
6. **Every time is a UTC instant.** Local time (`display_timezone`, Asia/Tashkent) is used only to
   format dates in report texts.
7. **Never guess.** An unreadable price is `None`, not a guess. An unclear product match is
   `ambiguous_product` with candidates, not the best guess. Missing history is
   `insufficient_data`, not `compliant`.
8. **Careful wording.** Texts say "according to the prices observed on <site>", never "the law
   was broken": the service reports observations, it is not a court.

## How a verdict is reached

`PromotionAnalyzer.analyze(claim, history, checked_at)`:

- Only observations in the claim's currency and **not out of stock** count (an out-of-stock
  price was not available to buyers).
- **Promotion start** = the earlier of two sources (`start_source`):
  - `site`: first observation of the trailing run at the promotional price (walk back from the
    newest observation while `amount == promo price`);
  - `label`: the start date printed on the label (`claim.promotion_start_date`, read by the model
    or sent in the manual check), at local midnight (`display_timezone`).
  If neither exists (offline-only promotion with no printed date), the start is **unknown**:
  `promotion_start`/window are `null`, `lowest_price_30d` and `history_coverage` are
  `inconclusive` (`reason = promotion_start_unknown`) and the verdict is `insufficient_data`.
  *Why not "today":* dating the promotion at the check time could hide a lower price from just
  before the real start, giving a false `compliant`.
- **Window** = `[start - 30 days, start)`. **Reference price** = lowest amount in the window.

Rules (`domain/rules/`), wired in `container.build_rules`:

| Code | Critical | Checks | Statuses |
|------|----------|--------|----------|
| `category_exemption` | no | Product category contains an exempt keyword (`rules.exempt_categories`; default: agricultural products per Resolution 662, keyword list is a guess to verify). Apostrophe variants (`'`, `‘`, `ʻ` ...) are folded | `exempt` / `passed` |
| `lowest_price_30d` | **yes** | Shown old price ≤ reference price | `failed` / `passed` / `inconclusive` (start unknown, or no history before the start) / `skipped` (no old price) |
| `history_coverage` | **yes** | History starts by the window start (+1 day grace) and covers ≥ 80% of its days | `passed` / `inconclusive` |
| `discount_percent_matches` | no | Advertised % equals `(old-new)/old` within 1 point | `failed` / `passed` / `skipped` |
| `current_price_matches` | no | Site's newest price (≤ 3 days old) equals the label's promo price | `passed` / `warning` / `inconclusive` / `skipped` (QR flow) |

`VerdictPolicy` precedence (first match wins): any `exempt` → `not_regulated`; no discount
advertised → `no_promotion`; any `failed` → `violation`; a critical rule `inconclusive` →
`insufficient_data`; otherwise `compliant`. Before rules run, the use case can return
`product_not_found` or `ambiguous_product`.

Note: a lower price seen in the window proves a violation **even when coverage is incomplete**;
incomplete coverage only prevents a `compliant` verdict.

## Module reference

### `domain/`
| Symbol | Purpose |
|--------|---------|
| `claim.PromotionClaim` | What the shop advertises: site, brand, model, name, `old_price`, `new_price`, `discount_percent`, currency, `source` (`photo`/`code`/`manual`). `with_listing_prices(point)` fills missing prices from the site (QR flow). |
| `product.ProductInfo` / `PricePoint` / `PriceHistory` | hisba-main's product and price-history rows. `PriceHistory` sorts points; `PricePoint.offered` is false when out of stock. |
| `product.ProductRef` / `ProductQuery` / `ProductCandidate` | Exact pointer (from a code) / fuzzy description (from a photo) / search hit with score. |
| `analysis.PromotionAnalyzer` | Computes `PromotionAnalysis` (start, window, reference price) once per check. |
| `rules.*` | One class per rule (see the table above). Base class `rules.base.Rule`. |
| `policy.VerdictPolicy` | Rule results → `Verdict`. |
| `money` | `parse_money` (spaces, `,` / `.` thousands, decimal comma or point: `"29.99"`, `"1.299,50"`, `"4.999.000"`), `parse_percent`, `discount_percent` (2 decimals, half-up, same as the crawler). |
| `ports` | `ImagePreprocessor`, `CodeReader` (gets the **original** bytes: small QR codes die when downscaled), `LinkResolver`, `ClaimExtractor`, `ProductCatalog`, `PriceHistorySource`, `Clock`. |
| `errors` | `ImageRejectedError`, `NotAPromotionError`, `UnsupportedCodeError` (→ 422), `ExtractionError`, `UpstreamError` (→ 502). |

### `application/`
| Symbol | Purpose |
|--------|---------|
| `verify_promotion.VerifyPromotion` | The core use case every entry point ends in: resolve product → load history → analyse → rules → verdict → `CheckReport`. |
| `check_photo.CheckPhoto` | Preprocess → read codes (a tracked-site QR wins over the model's product guess) → extract prices with the model → verify. If the model fails but a QR was found, continues with the site's prices. Sets `needs_review` when confidence < `llm.min_confidence`. |
| `check_code.CheckCode` | Scanned QR text → `ProductRef` → verify with the site's own prices. No model call. |
| `check_manual.CheckManual` | Client-sent claim, optionally with a chosen `product_id` (answer to `ambiguous_product`). |
| `product_resolver.ProductResolver` | `product_id` → `find_by_ref` → `search`. A search hit is auto-accepted only if score ≥ 0.85 and ≥ 0.10 ahead of the runner-up. |
| `rule_engine.RuleEngine` | Runs the configured rules; rejects duplicate codes. |
| `report.CheckReport` / `ReportWriter` | Result object / port for wording it. |
| `report_text_uz.UzbekReportWriter` | Uzbek templates keyed by `(rule code, status)`. A new rule needs a template here. Money is written in the rule's `currency` fact (`5 000 000 so'm`, `29.99 USD`), so a rule that reports money facts must also record `currency`. |

### `infrastructure/`
| Symbol | Purpose |
|--------|---------|
| `image.preprocessor.PillowImagePreprocessor` | EXIF-rotate, RGB, downscale to 1568 px, JPEG. Rejects non-images, < 300 px, > 40 MP. |
| `codes.zxing_reader.ZxingCodeReader` | QR / DataMatrix / EAN via zxing-cpp; a decoder failure returns `[]`, never fails the check. |
| `codes.link_resolver.HostLinkResolver` | Host → site code (`site_hosts` setting; subdomains match). Canonical URL: https, no `www.`, no fragment. |
| `hisba_main.client.HisbaMainClient` | httpx adapter implementing `ProductCatalog` and `PriceHistorySource`. 404 → `None`/`[]`; other errors → `UpstreamError`. |
| `llm.gemini_extractor.GeminiClaimExtractor` | **Default.** Gemini vision via `google-genai` (`client.aio.models.generate_content`) with `response_schema=ExtractedPromotion`, JSON validated by Pydantic. 429 → "quota exhausted"; safety/`MAX_TOKENS` finish reasons and invalid JSON → `ExtractionError`. Any transport failure is also `ExtractionError` (the SDK may use httpx, httpx2 or aiohttp). |
| `llm.anthropic_extractor.AnthropicClaimExtractor` | Claude vision via `messages.parse` with the same schema, effort `low`, no sampling params. Handles `refusal` / `max_tokens` stop reasons and SDK errors. |
| `llm.fallback.FallbackClaimExtractor` | Wraps two extractors. Asks the second (`llm.fallback_provider`, default off; e.g. Claude Haiku behind Gemini) when the first raises `ExtractionError` (rate limit, outage, bad output) or answers with confidence < `llm.fallback_min_confidence`; keeps the more confident answer; `NotAPromotionError` is never retried. A fallback without an API key is skipped with a warning. The report's `extraction.model` is the model that really produced the numbers. |
| `llm.unavailable.UnavailableExtractor` | Used when the chosen provider has no key: every photo extraction raises `ExtractionError` naming the missing key. |
| `llm.prompt` | `PROMPT_VERSION`, `load_prompt()`, `known_sites_line()`: shared by every provider. |
| `llm.schema.ExtractedPromotion` | Structured-output schema; prices are strings, mapped to `Decimal` in `to_claim`. Unknown site codes are dropped. |
| `llm/prompts/extract_promotion_v2.md` | The versioned system prompt (v2: prices keep their decimal point, so a `$29.99` tag is `29.99`, not `2999`; v1 kept for history). **Never edit a released prompt in place**: copy to `_v2`, bump `PROMPT_VERSION`, re-run the eval. Each report records `model` + `promptVersion`. |

### `evaluation/`
| Symbol | Purpose |
|--------|---------|
| `dataset.load_dataset` | Reads `<name>.jpg` + `<name>.expected.json` pairs (format: `eval/README.md`); malformed files raise `DatasetError`. |
| `runner.run_evaluation` | Photo -> preprocess -> extractor (same pipeline as `/v1/checks/photo` up to the model), scored per field; `null` expected = must not be reported (hallucination); prices compared as `Decimal`. |
| `report.format_report` | Text summary: accuracy per field, hallucinations, failures, confidence when right vs wrong. |

### `entrypoints/`
| Symbol | Purpose |
|--------|---------|
| `container.build_use_cases(settings, ports...)` | Wires use cases from ports; used by `Container` and by tests with fakes. |
| `container.build_rules(settings)` | The rule set. |
| `container.build_extractor(llm)` | Picks the vision provider (`llm.provider`: `gemini` / `anthropic`) and returns it with its close function; a missing key gives `UnavailableExtractor`. |
| `container.Container` | Owns the hisba-main httpx client and the vision client (`start`/`stop`). |
| `api.app.create_app(settings, container=None)` | FastAPI factory; maps domain errors to HTTP in one place. |
| `api.schemas` | Public camelCase contract (`CheckReportOut`, `CodeCheckIn`, `ManualCheckIn`). |
| `cli` | `serve`, `check <photo>`. |

## HTTP API

| Method | Path | Body | Purpose |
|--------|------|------|---------|
| `POST` | `/v1/checks/photo` | multipart `image` (≤ `api.max_upload_mb`) | Photo of a label, banner or page |
| `POST` | `/v1/checks/code` | `{"text": "<decoded QR>"}` | QR scanned by the client app |
| `POST` | `/v1/checks/manual` | `{productId?, siteCode?, brand?, model?, productName?, oldPrice?, newPrice?, discountPercent?, currency?}` | Chosen candidate / corrected prices |
| `GET` | `/v1/meta` | | UI reference data: verdict labels + badge tone, rule codes, sites, upload limit |
| `GET` | `/health` | | Liveness |

Every check returns `CheckReportOut`: `verdict`, `title`, `summary`, `needsReview`, `claim`,
`product`, `candidates`, `analysis` (`referencePrice`, `realDiscountPercent`, window, ...),
`rules[]` (`code`, `status`, `critical`, `message`), `history[]` (for the chart), `extraction`.
Checks are synchronous (one model call, a few seconds); a queue is not needed yet.

**For the frontend:**
- Swagger UI: `/docs` (`/` redirects there), ReDoc: `/redoc`, spec: `/openapi.json`. The spec
  carries the frontend flow, field descriptions, a real `violation` example and every error
  example. Texts live in `api/docs.py` and the `Field(description=...)`s of `api/schemas.py`.
- TypeScript types: `uv run hisba-ai openapi --out openapi.json` (offline), then
  `npx openapi-typescript openapi.json -o app/types/hisba-ai.d.ts` in hisba-erp.
- **One error shape** everywhere, validation included: `{"error": "<code>", "detail": "..."}`
  (`api/errors.py`). Codes: `invalid_request`, `image_rejected`, `image_too_large` (413),
  `not_a_promotion`, `unsupported_code` (422), `extraction_failed`, `upstream_failed` (502).
- **CORS**: `api.cors_allowed_origins` (default: the ERP on ports 6001 (compose) and 8000 (dev)); credentials and
  the `Authorization` header are allowed because hisba-erp's axios interceptor sends a bearer
  token. The token is not checked yet.
- The Swagger example `api/examples/check_report_violation.json` is real service output (fake
  history); a test validates it against `CheckReportOut`, regenerate it when the schema changes.

## Saving checks (hisba-main `POST /api/check-results`)

Every finished check (photo, code, manual) is handed to `CheckRecorder` (`application/check_results.py`),
which calls a `CheckResultSink`. The hisba-main sink (`infrastructure/hisba_main/results.py`) POSTs
this camelCase JSON; money/percents are decimal strings, times ISO-8601 UTC:

```
{ source, verdict, siteCode, productId, currency,
  claim:      { siteCode, brand, model, productName, oldPrice, newPrice, discountPercent, currency, source },
  analysis:   { promotionStart, promotionStartObserved, windowStart, windowEnd, referencePrice, realDiscountPercent } | null,
  rules:      [ { code, status, critical, facts } ],
  extraction: { model, promptVersion, confidence } | null,
  needsReview, imageSha256 | null, checkedAt }
```

- **Best-effort:** any failure (endpoint missing, 5xx, timeout) is logged and swallowed; the
  recorder bounds the wait with `results.timeout_seconds` (3 s). The user's answer never depends on it.
- **Off by default** (`HISBA_RESULTS__ENABLED=false`) until hisba-main ships the endpoint.
- **No secrets, no photo:** only the photo's SHA-256 is sent. `X-API-Key` (from `INTERNAL_API_KEY`) is
  a header on the shared hisba-main client, never part of the body.
- **Optional auth header:** if `INTERNAL_API_KEY` (or `HISBA_INTERNAL_API_KEY`) is set, every call to
  hisba-main carries `X-API-Key`. hisba-ai's own API is not protected by it yet.

## Contract with hisba-main

Implemented in hisba-main and verified against it (2026-11-29). This is what `HisbaMainClient`
calls; agree on any change before touching either side. JSON is camelCase, money is a JSON number or string parsed as `BigDecimal`,
times are ISO-8601 UTC instants.

```
GET  /api/products/{id}                                  -> ProductDto | 404
GET  /api/products/lookup?siteCode=&url=&externalId=     -> ProductDto | 404
     url is canonical (https, no "www.", no fragment); compare against products.url the same way.
POST /api/products/search                                -> [ { product: ProductDto, score: 0..1 } ]
     { siteCode?, brand?, model?, name?, limit }          best first; model match should dominate
GET  /api/product-price-history/{productId}?from=&to=    -> { productId, points: [PricePointDto] } | 404

ProductDto    { id, siteCode, siteName, name, brand, model, category, url, imageUrl }
PricePointDto { scrapedAt, amount, oldAmount, discountPercent, currency, availability }
              availability: IN_STOCK | OUT_OF_STOCK | PRE_ORDER | UNKNOWN
```

## Configuration (`config/settings.py`)

Env prefix `HISBA_`, `__` for nesting (`HISBA_RULES__LOOKBACK_DAYS=30`), `.env` supported (see
`.env.example`). Groups: `api`, `hisba_main`, `llm`, `image`, `rules`, `matching`, plus
`site_hosts` (QR host → crawler site code; codes must equal the crawler's site names) and
`display_timezone`.

## How to add ...

- **A rule:** a `Rule` subclass in `domain/rules/` (pure, structured facts), one line in
  `container.build_rules`, templates in `report_text_uz._RULE_TEMPLATES` for each status it can
  return, and tests in `tests/unit/domain/test_rules.py`. Decide whether it is `critical`.
- **A model provider** (self-hosted Qwen-VL via Ollama, OCR + text model, ...): a class
  implementing `ClaimExtractor` in `infrastructure/llm/` that reuses `llm.prompt` and
  `ExtractedPromotion.to_extraction`, a value in `LlmSettings.provider`, and a `case` in
  `container.build_extractor`. Nothing else changes.
- **A site:** add its host to `site_hosts`. If its QR codes do not carry the product URL, add a
  site-specific `LinkResolver`.
- **A language:** another `ReportWriter` implementation.

## Testing rules

- Unit tests never touch the network. Use the fakes in `tests/fakes.py` and
  `build_use_cases(...)` with them; the API is tested with a fake container
  (`tests/unit/api/test_api.py`).
- History helpers in `tests/conftest.py`: `day(n)`, `point(...)`, `daily(start, end, amount, old)`.
- Every rule needs a "fails", a "passes" and an "inconclusive/skipped" test.
- The extractor is tested against a fake SDK client (request shape + response handling).

## Known gaps / TODO

- The dev database has only one day of history: until ~30 daily crawls exist, every promotion
  check is `insufficient_data`.
- Gemini free-tier quotas are small and change often; set
  `HISBA_LLM__FALLBACK_PROVIDER=anthropic` to fall back to Claude Haiku (paid) when Gemini is
  rate limited, down or unsure.
- The exempt category keywords are a guess for "agricultural products" (Resolution 662, as quoted
  in the project spec): verify them against lex.uz and the crawler's real category names.
- Eval set: the harness exists (`hisba-ai evaluate`, format in `eval/README.md`) but the set is
  empty: it needs 50–100 real Uzbek photos with ground truth, run on every prompt/model change.
- Results are stored in hisba-main (see "Saving checks"); there is still no operator review queue for `needsReview`.
- Fiscal receipts (`ofd.soliq.uz` QR) and DataMatrix "Asl belgisi" codes are read but not used.
- No authentication or rate limiting on the API.
