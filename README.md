# hisba-ai

Checks whether a shop's promotion follows the 30-day lowest-price rule. A user sends a photo of
a price tag (or the text of a QR code on a shelf label). The service works out which product it
is, loads its price history from hisba-main, applies the rules and answers in Uzbek.

```bash
uv sync
cp .env.example .env          # set GEMINI_API_KEY (free) and HISBA_HISBA_MAIN__BASE_URL
uv run hisba-ai serve         # http://localhost:8082/docs
```

Architecture, rules, API, and the contract hisba-main must implement: see [AGENTS.md](AGENTS.md).
