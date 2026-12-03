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

**Principle: the model reads, code decides, the model words.** The vision model only
transcribes the label into a `PromotionClaim`. Every legal check is deterministic code over the
price history that hisba-main stores. An LLM never decides whether a promotion is legal. In the
AI chat (`/v1/promotions/{id}/explain`) a language model only **explains** a verdict code has
already reached, from facts it is given; an answer that mentions an amount not in those facts is
thrown away (`answer_guard`).

Fake-discount warning flow (Kafka, no HTTP):

```
hisba-main ──► Kafka "warning-promotion" (fakeDiscount + evidence + full promotion, per admin send)
           ──► WarningConsumer ──► ReportPromotionWarning:
               PromotionEvaluator (own re-check) ──► warning_facts ──► model (warning_report_v1)
               ──► answer_guard ──► WarningDossier (figures, signals, time-ordered evidence)
               ──► PDF (reportlab + matplotlib charts) ──► Mailer (SMTP, or ./outbox)
```

AI chat flow:

```
promotionId ──► hisba-main GET /api/promotions/{id} (facts: run, 30/120-day windows, history)
            ──► PromotionEvaluator (same rules as every check, known start) ──► verdict
            ──► build_facts ──► language model (explain_promotion_v1) ──► answer_guard
            ──► answer (ai)  or, on any model failure / rejected answer, template text
```

**Cost principle: no AI when a code exists.** A QR scan costs zero model calls. A photo costs
one vision call: by default `gemini-3.5-flash-lite` on the **free tier** (daily quota), or
`claude-haiku-5-5` (paid, ~$0.0004 per photo) with `HISBA_LLM__PROVIDER=anthropic`. The report
text comes from templates, not from a model. A chat explanation is one text call to the same
model (~1-2k tokens), with a free template fallback.

### Responsibility split

| Service | Owns |
|---------|------|
| **hisba-crawler** | Crawling sites daily, publishing products and prices to Kafka. |
| **hisba-main** | Products, the price history, product search/matching. **The single source of truth for prices.** |
| **hisba-ai** (this repo) | Reading photos/codes into a claim, applying the rules, wording the verdict. **Stateless: no database.** Kafka only as a consumer of hisba-main's `warning-promotion` topic (reports by e-mail). It never talks to the crawler or to a database directly. |

## Commands

```bash
uv sync                                  # install deps (Python 3.12, uv)
uv run pytest                            # tests
uv run ruff check . && uv run ruff format --check .
uv run mypy src tests                    # strict mode
uv run hisba-ai serve                    # API, Swagger at http://localhost:8082/docs
uv run hisba-ai check photo.jpg          # one photo -> JSON report (real hisba-main + model)
```

**All four checks (pytest, ruff check, ruff format --check, mypy) must pass before a change is done.**

Photo checks need a key for the chosen provider: `HISBA_LLM__GEMINI__API_KEY` (or the plain
`GEMINI_API_KEY` / `GOOGLE_API_KEY` env var) for Gemini, `HISBA_LLM__ANTHROPIC__API_KEY` (or
`ANTHROPIC_API_KEY`) for Claude. Plain provider env vars are read from the process environment
only, not from `.env`. **Without a key the service still starts**: the photo endpoint answers 502
`extraction_failed` (unless the label has a QR), QR and manual checks work normally. The shared
`docker-compose.yml` lives in `../hisba-infra` (with its single `.env`); this repo ships only its `Dockerfile`.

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
   was broken": the service reports observations, it is not a court. Laws are cited only from
   `application/legal_basis.py` (chosen by code per verdict, checked against lex.uz); the model
   gets them in `legal_basis` facts and may say prices "do not meet" a requirement or "have signs
   of" what a provision describes, never that the shop broke the law. The final legal assessment
   belongs to the competent authority.

## How a verdict is reached

`PromotionAnalyzer.analyze(claim, history, checked_at)`:

- Only observations in the claim's currency and **not out of stock** count (an out-of-stock
  price was not available to buyers).
- **Promotion start** = first observation of the trailing run at the promotional price (walk back
  from the newest observation while `amount == promo price`). If the newest observation is not at
  the promo price (offline-only promotion, or it started after the last crawl), the start is
  unknown and `checked_at` is used (`promotion_start_observed = false`).
- **Window** = `[start - 30 days, start)`. **Reference price** = lowest amount in the window.

Rules (`domain/rules/`), wired in `container.build_rules`:

| Code | Critical | Checks | Statuses |
|------|----------|--------|----------|
| `category_exemption` | no | Product category contains an exempt keyword (`rules.exempt_categories`, empty by default) | `exempt` / `passed` |
| `lowest_price_30d` | **yes** | Shown old price ≤ reference price | `failed` / `passed` / `inconclusive` (no history before the start) / `skipped` (no old price) |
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
| `warning.PromotionWarning` / `FakeDiscount` / `FakeDiscountEvidence` / `FakeDiscountType` | A `warning-promotion` record: hisba-main's detection (`PRICE_RAISED_BEFORE_DISCOUNT`, `INFLATED_OLD_PRICE`), its evidence numbers as sent, the sender and the full `Promotion`. Unknown types are dropped. |
| `analysis.PromotionAnalyzer` | Computes `PromotionAnalysis` (start, window, reference price) once per check. |
| `rules.*` | One class per rule (see the table above). Base class `rules.base.Rule`. |
| `policy.VerdictPolicy` | Rule results → `Verdict`. |
| `money` | `parse_money`, `parse_percent`, `discount_percent` (2 decimals, half-up, same as the crawler). |
| `ports` | `ImagePreprocessor`, `CodeReader` (gets the **original** bytes: small QR codes die when downscaled), `LinkResolver`, `ClaimExtractor`, `ProductCatalog`, `PriceHistorySource`, `Clock`. |
| `errors` | `ImageRejectedError`, `NotAPromotionError`, `UnsupportedCodeError` (→ 422), `ExtractionError`, `UpstreamError` (→ 502). |

### `application/`
| Symbol | Purpose |
|--------|---------|
| `evaluator.PromotionEvaluator` | **The judgement, written once:** analyse → rules → verdict → worded `CheckReport` (`evaluate`), or the report for an unresolved product (`unresolved`). Every flow ends here. |
| `verify_promotion.VerifyPromotion` | Flows that start from a claim (photo, QR, manual): resolve product → load history → `PromotionEvaluator`. |
| `check_photo.CheckPhoto` | Preprocess → read codes (a tracked-site QR wins over the model's product guess) → extract prices with the model → verify. If the model fails but a QR was found, continues with the site's prices. Sets `needs_review` when confidence < `llm.min_confidence`. |
| `check_code.CheckCode` | Scanned QR text → `ProductRef` → verify with the site's own prices. No model call. |
| `check_manual.CheckManual` | Client-sent claim, optionally with a chosen `product_id` (answer to `ambiguous_product`). |
| `explain_promotion.ExplainPromotion` | AI chat: promotion from hisba-main → `Promotion.claim()` (prices at the start) → `PromotionEvaluator` with `known_start=startedAt` → `build_facts` → `PromotionExplainer`. Falls back to template text (`AnswerSource.TEMPLATE`) on `ExplanationError`, a blank answer or an answer that fails the guard; never fails because of the model. |
| `grounded.grounded_text` | One model call whose text is used only if non-blank and every amount is in the facts; otherwise the caller's template. Shared by the chat and the warning report. |
| `report_warning.ReportPromotionWarning` | Warning → own re-check (`known_start`) → AI analysis (`warning_facts`, guarded, `template_analysis` fallback) → `WarningDossier` → `DossierRenderer` (PDF) → `Mailer`. `prepare` builds the PDF only; `execute` also mails it (a `DeliveryError` propagates so the consumer retries). |
| `warning_dossier` | The report content, worded by code: `KeyFigure`s (shown old price, promo price, 30-day lowest, advertised and real discount + "N% qimmat" note), `signal_texts`, time-ordered `EvidenceStep`s, `warning_facts` for the model. Port `DossierRenderer`. |
| `legal_basis.legal_basis(verdict, price_raised=)` | The legal provisions for a result, most relevant first, each with an `assessment` worded by code: `violation` → VMQ 662 (Chakana savdo qoidalari XVII⁴ bob: 30-day lowest price, ban on artificial raises), Consumer protection law art. 6 and 7, Advertising law art. 5, E-commerce law art. 9-10, Competition law art. 21; `compliant` → 662 + art. 6; `insufficient_data` / `not_regulated` → 662. `requirement` texts were checked on lex.uz (2026-12-03); for art. 7 only its title was verifiable. A law change = edit here + tests. |
| `explanation_facts.build_facts` | The only data the model may use: verdict, rule messages, product, promotion prices, 30/120-day windows, legal old price and real discount, `legal_basis` (`cite_as`, `act`, `provision`, `requirement`, `assessment`), formatted by the `ReportWriter` ("3 500 000 so'm", "12.09.2026"). |
| `answer_guard.unknown_amounts` | Amounts (≥ 4 digits, any grouping) in the answer that are not in the facts; dates are ignored and years from fact dates allowed. Non-empty → the answer is rejected. |
| `product_resolver.ProductResolver` | `product_id` → `find_by_ref` → `search`. A search hit is auto-accepted only if score ≥ 0.85 and ≥ 0.10 ahead of the runner-up. |
| `rule_engine.RuleEngine` | Runs the configured rules; rejects duplicate codes. |
| `report.CheckReport` / `ReportWriter` | Result object / port for wording it. |
| `report_text_uz.UzbekReportWriter` | Uzbek templates keyed by `(rule code, status)`. A new rule needs a template here. |

### `infrastructure/`
| Symbol | Purpose |
|--------|---------|
| `image.preprocessor.PillowImagePreprocessor` | EXIF-rotate, RGB, downscale to 1568 px, JPEG. Rejects non-images, < 300 px, > 40 MP. |
| `codes.zxing_reader.ZxingCodeReader` | QR / DataMatrix / EAN via zxing-cpp; a decoder failure returns `[]`, never fails the check. |
| `codes.link_resolver.HostLinkResolver` | Host → site code (`site_hosts` setting; subdomains match). Canonical URL: https, no `www.`, no fragment. |
| `hisba_main.client.HisbaMainClient` | httpx adapter implementing `ProductCatalog` and `PriceHistorySource`. 404 → `None`/`[]`; other errors → `UpstreamError`. |
| `llm.gemini_extractor.GeminiClaimExtractor` | **Default.** Gemini vision via `google-genai` (`client.aio.models.generate_content`) with `response_schema=ExtractedPromotion`, JSON validated by Pydantic. 429 → "quota exhausted"; safety/`MAX_TOKENS` finish reasons and invalid JSON → `ExtractionError`. Any transport failure is also `ExtractionError` (the SDK may use httpx, httpx2 or aiohttp). |
| `llm.anthropic_extractor.AnthropicClaimExtractor` | Claude vision via `messages.parse` with the same schema, effort `low`, no sampling params. Handles `refusal` / `max_tokens` stop reasons and SDK errors. |
| `llm.unavailable.UnavailableExtractor` | Used when the chosen provider has no key: every photo extraction raises `ExtractionError` naming the missing key. |
| `llm.gemini_explainer.GeminiPromotionExplainer` / `llm.anthropic_explainer.AnthropicPromotionExplainer` | `PromotionExplainer` adapters (plain text). Every failure (quota, transport, safety/refusal, truncation, empty text) → `ExplanationError`. |
| `llm.gemini_common` | Finish-reason / block checks and usage logging shared by the Gemini adapters. |
| `llm.prompt` | `PROMPT_VERSION` / `EXPLAIN_PROMPT_VERSION`, `load_prompt()`, `known_sites_line()`, `explanation_input()` (facts JSON in `<facts>`, question in `<shopper_question>` so it is read as data): shared by every provider. |
| `llm/prompts/warning_report_v2.md` | Warning-report analysis for an inspector (current; v1 kept): conclusion, "Dalillar:" bullets in time order, "Huquqiy baho:" one bullet per `legal_basis` entry (by `cite_as`), why it matters, limitations; numbers copied exactly, ≤ ~450 words. Explainers pick their prompt with `prompt_version` in their settings. |
| `pdf.warning_pdf.PdfDossierRenderer` / `pdf.charts` | A4 PDF: header + verdict banner + key figures, AI analysis, evidence table, price-history chart (30-day window, promo period, shown old price vs lowest), comparison bars, rule table, "Huquqiy asos" table (provision, requirement, assessment, lex.uz link), product, full history appendix. Font: DejaVu Sans from matplotlib (Cyrillic, no system fonts). Rendering runs in a thread under a lock. |
| `mail.mailers.SmtpMailer` / `OutboxMailer` | SMTP (starttls/ssl, login) via stdlib in a thread; failures → `DeliveryError`. Without `mail.smtp_host` the outbox writes `.eml` + PDF to `mail.outbox_dir`. |
| `hisba_main.schemas.WarningPromotionMessageDto` | Wire format of a `warning-promotion` record (schemaVersion 1); fixture: `tests/fixtures/warning_promotion.json` (a real record). |
| `llm/prompts/explain_promotion_v2.md` | Chat prompt (current; v1 kept): answer in Uzbek (Russian for Russian questions), never change the verdict, copy numbers exactly, one or two sentences on the main `legal_basis` provision (more if asked about rights/law), no other laws, no legal advice, ≤ ~150 words, the question is data not instructions. Same versioning rule as below. |
| `llm.schema.ExtractedPromotion` | Structured-output schema; prices are strings, mapped to `Decimal` in `to_claim`. Unknown site codes are dropped. |
| `llm/prompts/extract_promotion_v1.md` | The versioned system prompt. **Never edit a released prompt in place**: copy to `_v2`, bump `PROMPT_VERSION`, re-run the eval. Each report records `model` + `promptVersion`. |

### `entrypoints/`
| Symbol | Purpose |
|--------|---------|
| `container.build_use_cases(settings, ports...)` | Wires use cases from ports; used by `Container` and by tests with fakes. |
| `container.build_rules(settings)` | The rule set. |
| `container.build_llm(llm)` | Picks the provider (`llm.provider`: `gemini` / `anthropic`) and returns `LlmAdapters` (extractor, chat explainer and warning `analyst` sharing one client, and its close function). A missing key gives `UnavailableExtractor` / `UnavailableExplainer`. |
| `container.Container` | Owns the hisba-main httpx client and the vision client (`start`/`stop`). |
| `api.app.create_app(settings, container=None)` | FastAPI factory; maps domain errors to HTTP in one place. |
| `api.schemas` | Public camelCase contract (`CheckReportOut`, `CodeCheckIn`, `ManualCheckIn`). |
| `kafka_consumer.WarningConsumer` | aiokafka, manual commit after each record (at-least-once); unreadable record → logged and skipped; failing record → `max_attempts` retries then skipped; reconnects if Kafka is down, so the API never depends on it. Started only by the server (`create_app` builds `Container(settings, consume_warnings=True)`) when `kafka.enabled`; CLI commands never join the consumer group. |
| `container.build_mailer` / `build_renderer` | SMTP or outbox; the PDF renderer. |
| `cli` | `serve`, `check <photo>`, `warning <record.json> [--out f.pdf] [--send]` (PDF from a saved Kafka record). |

## HTTP API

| Method | Path | Body | Purpose |
|--------|------|------|---------|
| `POST` | `/v1/checks/photo` | multipart `image` (≤ `api.max_upload_mb`) | Photo of a label, banner or page |
| `POST` | `/v1/checks/code` | `{"text": "<decoded QR>"}` | QR scanned by the client app |
| `POST` | `/v1/checks/manual` | `{productId?, siteCode?, brand?, model?, productName?, oldPrice?, newPrice?, discountPercent?, currency?}` | Chosen candidate / corrected prices |
| `POST` | `/v1/promotions/{promotionId}/explain` | optional `{"question": "..."}` (≤ 500 chars) | **AI chat** about a promotion from hisba-main's `/api/promotions` → `PromotionExplanationOut` (`answer`, `answerSource` `ai`/`template`, `verdict`, `promotion`, full `check`); unknown id → 404 `promotion_not_found` |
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
GET  /api/promotions/{promotionId}                       -> PromotionDetailsDto | 404
     id = price row that started the run (any row inside it also works); facts only, no verdict

ProductDto    { id, siteCode, siteName, name, brand, model, category, url, imageUrl }
PricePointDto { scrapedAt, amount, oldAmount, discountPercent, currency, availability }
              availability: IN_STOCK | OUT_OF_STOCK | PRE_ORDER | UNKNOWN
PromotionDetailsDto { id, status (ACTIVE|ENDED), product: ProductDto, site { id, name },
              startedAt, endedAt?, firstPrice, lastPrice (PricePointDto),
              duringPromotion { observations, min/maxAmount, min/maxDiscountPercent },
              lastPriceBeforePromotion?, before30Days / before120Days { from, to, observations,
              inStockObservations, minAmount, maxAmount, averageAmount }, history: [PricePointDto] }
```

## Configuration (`config/settings.py`)

Env prefix `HISBA_`, `__` for nesting (`HISBA_RULES__LOOKBACK_DAYS=30`), `.env` supported (see
`.env.example`). Groups: `api`, `hisba_main`, `llm` (provider, keys, models,
`explain_max_output_tokens` / `warning_max_output_tokens`), `image`, `rules`, `matching`,
`kafka` (`enabled`, `bootstrap_servers`, `warning_topic`, `group_id`, retries), `mail`
(`recipients`, `sender`, `smtp_*`, `outbox_dir`), plus
`site_hosts` (QR host → crawler site code; codes must equal the crawler's site names) and
`display_timezone`.

## How to add ...

- **A rule:** a `Rule` subclass in `domain/rules/` (pure, structured facts), one line in
  `container.build_rules`, templates in `report_text_uz._RULE_TEMPLATES` for each status it can
  return, and tests in `tests/unit/domain/test_rules.py`. Decide whether it is `critical`.
- **A model provider** (self-hosted Qwen-VL via Ollama, OCR + text model, ...): a class
  implementing `ClaimExtractor` in `infrastructure/llm/` that reuses `llm.prompt` and
  `ExtractedPromotion.to_extraction`, a value in `LlmSettings.provider`, and a `case` in
  `container.build_llm` (plus a `PromotionExplainer` adapter if the provider should also
  serve the chat). Nothing else changes.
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
- Gemini free-tier quotas are small and change often; there is no automatic fallback to a
  second provider yet (a composite `ClaimExtractor` would add it without other changes).
- The exempt category list must come from the actual legal text (`rules.exempt_categories`).
- Eval set: 50–100 real photos with ground truth, run on every prompt/model change.
- Results are not stored (no audit trail, no operator review queue for `needsReview`).
- The AI chat answers one question per request with no conversation memory; follow-up
  questions are answered from the same facts, not from earlier answers.
- The answer guard checks amounts only; percentages and dates in the answer are not verified.
- Warning reports are not de-duplicated: the same fake discount sent twice is mailed twice
  (by design: each send is an admin action). A record that fails all retries is skipped and
  must be resent from hisba-main (no dead-letter topic yet).
- Local runs use their own consumer group (`hisba-ai-local` in `.env`) so they do not take
  records from the docker container.
- Legal texts are a snapshot (lex.uz, 2026-12-03). The E-commerce law has changes effective
  2026-12-12 and the Advertising law lists a revision dated 2027-02-11: re-check
  `legal_basis.py` when laws change. VMQ 662 exempts agricultural products: set
  `rules.exempt_categories` to the matching site categories.
- The model's legal sentences are not machine-checked (only amounts are); the prompt limits
  it to `legal_basis`.
- Fiscal receipts (`ofd.soliq.uz` QR) and DataMatrix "Asl belgisi" codes are read but not used.
- No authentication or rate limiting on the API.
