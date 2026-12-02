from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from hisba_ai.config import Settings
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.errors import ExplanationError, ImageRejectedError, NotAPromotionError
from hisba_ai.domain.ports import Extraction, PreparedImage
from hisba_ai.domain.product import ProductCandidate
from hisba_ai.entrypoints.api.app import create_app
from hisba_ai.entrypoints.container import UseCases, build_use_cases
from tests.conftest import daily, day, make_product, make_promotion, series
from tests.fakes import (
    InMemoryCatalog,
    InMemoryHistory,
    InMemoryPromotions,
    RecordingMailer,
    StubCodes,
    StubExplainer,
    StubExtractor,
    StubRenderer,
)

PRODUCT = make_product()


class RejectingPreprocessor:
    async def prepare(self, data: bytes) -> PreparedImage:
        if data == b"bad":
            raise ImageRejectedError("file is not a readable image")
        return PreparedImage(data=data, media_type="image/jpeg", width=900, height=900)


class FakeContainer:
    def __init__(self, settings: Settings) -> None:
        self.catalog = InMemoryCatalog()
        self.catalog.add(PRODUCT, url="https://idea.uz/product/ww70t4020ee")
        self.catalog.hits.append(ProductCandidate(PRODUCT, 0.99))
        self.history = InMemoryHistory(
            {PRODUCT.id: series(daily(0, 40, 3_500_000), daily(40, 43, 3_000_000, old=5_000_000))}
        )
        self.extractor = StubExtractor(
            Extraction(
                claim=PromotionClaim(
                    source=ClaimSource.PHOTO,
                    brand="Samsung",
                    model="WW70T4020EE",
                    old_price=Decimal(5_000_000),
                    new_price=Decimal(3_000_000),
                    discount_percent=Decimal(40),
                ),
                confidence=0.9,
                model="test-model",
                prompt_version="test_v1",
            )
        )
        self.promotions = InMemoryPromotions()
        self.explainer = StubExplainer()
        self._use_cases = build_use_cases(
            settings,
            catalog=self.catalog,
            history=self.history,
            promotions=self.promotions,
            extractor=self.extractor,
            explainer=self.explainer,
            analyst=StubExplainer(),
            mailer=RecordingMailer(),
            renderer=StubRenderer(),
            codes=StubCodes(),
            preprocessor=RejectingPreprocessor(),
            clock=lambda: day(43),
        )
        self.started = self.stopped = False

    @property
    def use_cases(self) -> UseCases:
        return self._use_cases

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


@pytest.fixture
def container(settings: Settings) -> FakeContainer:
    return FakeContainer(settings)


@pytest.fixture
def api(settings: Settings, container: FakeContainer) -> Iterator[TestClient]:
    settings.api.max_upload_mb = 1
    with TestClient(create_app(settings, container)) as client:
        yield client


def test_lifespan_starts_and_stops_container(settings: Settings) -> None:
    fake = FakeContainer(settings)
    with TestClient(create_app(settings, fake)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert fake.started
    assert fake.stopped


def test_photo_check(api: TestClient) -> None:
    response = api.post("/v1/checks/photo", files={"image": ("tag.jpg", b"jpeg", "image/jpeg")})

    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "violation"
    assert body["title"] == "Aksiya qoidaga mos emas"
    assert body["claim"]["oldPrice"] == "5000000"
    assert body["analysis"]["referencePrice"] == "3500000"
    assert body["analysis"]["realDiscountPercent"] == "14.29"
    assert body["product"]["siteCode"] == "idea"
    assert body["extraction"] == {
        "model": "test-model",
        "promptVersion": "test_v1",
        "confidence": 0.9,
    }
    assert body["history"][0]["amount"] == "3500000"
    assert {r["code"] for r in body["rules"]} >= {"lowest_price_30d", "history_coverage"}


def test_code_check(api: TestClient) -> None:
    response = api.post("/v1/checks/code", json={"text": "https://idea.uz/product/ww70t4020ee"})

    assert response.status_code == 200
    assert response.json()["claim"]["source"] == "code"


def test_manual_check(api: TestClient) -> None:
    response = api.post(
        "/v1/checks/manual",
        json={"productId": PRODUCT.id, "oldPrice": "3500000", "newPrice": "3000000"},
    )

    assert response.status_code == 200
    assert response.json()["verdict"] == "compliant"


@pytest.mark.parametrize(
    ("path", "kwargs", "status", "error"),
    [
        ("/v1/checks/code", {"json": {"text": "https://example.com"}}, 422, "unsupported_code"),
        ("/v1/checks/photo", {"files": {"image": ("x", b"bad")}}, 422, "image_rejected"),
        (
            "/v1/checks/photo",
            {"files": {"image": ("x", b"0" * (1024 * 1024 + 1))}},
            413,
            "image_too_large",
        ),
        ("/v1/checks/photo", {"data": {}}, 422, "invalid_request"),
        ("/v1/checks/code", {"json": {"text": ""}}, 422, "invalid_request"),
    ],
)
def test_errors_have_one_shape(
    api: TestClient, path: str, kwargs: dict[str, object], status: int, error: str
) -> None:
    response = api.post(path, **kwargs)  # type: ignore[arg-type]
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error", "detail"}
    assert body["error"] == error


def test_not_a_promotion_is_422(api: TestClient, container: FakeContainer) -> None:
    container.extractor.error = NotAPromotionError("cat")
    response = api.post("/v1/checks/photo", files={"image": ("x.jpg", b"jpeg")})
    assert response.status_code == 422
    assert response.json()["error"] == "not_a_promotion"


def test_manual_validation_names_the_field(api: TestClient) -> None:
    response = api.post("/v1/checks/manual", json={"newPrice": "-1"})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"
    assert response.json()["detail"].startswith("newPrice:")


# ---------------------------------------------------------------- frontend support
def test_cors_allows_the_frontend(api: TestClient) -> None:
    response = api.options(
        "/v1/checks/code",
        headers={
            "Origin": "http://localhost:6001",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:6001"
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_cors_rejects_other_origins(api: TestClient) -> None:
    response = api.options(
        "/v1/checks/code",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in response.headers


def test_meta(api: TestClient) -> None:
    body = api.get("/v1/meta").json()

    verdicts = {v["code"]: v for v in body["verdicts"]}
    assert verdicts["violation"] == {
        "code": "violation",
        "title": "Aksiya qoidaga mos emas",
        "tone": "danger",
    }
    assert len(verdicts) == 7
    assert body["ruleCodes"][1] == "lowest_price_30d"
    assert body["sites"] == ["alifshop", "idea", "openshop"]
    assert body["maxUploadMb"] == 1
    assert body["visionProvider"] == "gemini"


def test_root_redirects_to_swagger(api: TestClient) -> None:
    response = api.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/docs"


def test_openapi_is_ready_for_frontend_codegen(api: TestClient) -> None:
    spec = api.get("/openapi.json").json()

    assert set(spec["paths"]) == {
        "/v1/checks/photo",
        "/v1/checks/code",
        "/v1/checks/manual",
        "/v1/promotions/{promotionId}/explain",
        "/v1/meta",
        "/health",
    }
    photo = spec["paths"]["/v1/checks/photo"]["post"]
    assert set(photo["responses"]) >= {"200", "413", "422", "502"}
    example = photo["responses"]["200"]["content"]["application/json"]["example"]
    assert example["verdict"] == "violation"
    # Money is a string in responses, so generated TS types never use number for prices.
    analysis = spec["components"]["schemas"]["AnalysisOut"]["properties"]["referencePrice"]
    assert [s["type"] for s in analysis["anyOf"]] == ["string", "null"]
    assert spec["components"]["schemas"]["ErrorOut"]["required"] == ["error", "detail"]


def test_openapi_example_matches_the_schema() -> None:
    from hisba_ai.entrypoints.api.docs import violation_example
    from hisba_ai.entrypoints.api.schemas import CheckReportOut

    report = CheckReportOut.model_validate(violation_example())
    assert report.verdict.value == "violation"


@pytest.mark.parametrize("origin", ["http://localhost:8000", "http://127.0.0.1:8000"])
def test_cors_allows_the_dev_frontend(api: TestClient, origin: str) -> None:
    response = api.options(
        "/v1/checks/photo",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert response.headers["access-control-allow-origin"] == origin


# ---------------------------------------------------------------- AI chat about a promotion
PROMO_ID = "01a2f3c4-7b8d-4e9f-a0b1-c2d3e4f5a6b7"


@pytest.fixture
def promo(container: FakeContainer) -> str:
    points = series(daily(0, 40, 3_500_000), daily(40, 43, 3_000_000, old=5_000_000))
    promotion = make_promotion(points, 40, promotion_id=PROMO_ID)
    container.promotions.promotions[PROMO_ID] = promotion
    return PROMO_ID


def test_explain_promotion(api: TestClient, container: FakeContainer, promo: str) -> None:
    response = api.post(f"/v1/promotions/{promo}/explain", json={"question": "Rostmi?"})

    assert response.status_code == 200
    body = response.json()
    assert body["promotionId"] == promo
    assert body["question"] == "Rostmi?"
    assert body["answer"] == container.explainer.text
    assert body["answerSource"] == "ai"
    assert body["model"] == "stub-model"
    assert body["verdict"] == "violation"
    assert body["title"] == "Aksiya qoidaga mos emas"
    assert body["promotion"]["status"] == "active"
    assert body["promotion"]["firstPrice"]["oldAmount"] == "5000000"
    assert body["promotion"]["before30Days"]["minAmount"] == "3500000"
    assert body["check"]["analysis"]["realDiscountPercent"] == "14.29"
    assert body["check"]["claim"]["source"] == "promotion"


def test_explain_without_body(api: TestClient, promo: str) -> None:
    response = api.post(f"/v1/promotions/{promo}/explain")
    assert response.status_code == 200
    assert response.json()["question"] is None


def test_explain_falls_back_to_template(
    api: TestClient, container: FakeContainer, promo: str
) -> None:
    container.explainer.error = ExplanationError("quota exhausted")

    body = api.post(f"/v1/promotions/{promo}/explain").json()

    assert body["answerSource"] == "template"
    assert body["model"] is None
    assert body["answer"].startswith("Idea saytidagi narxlarga ko'ra")


@pytest.mark.parametrize(
    ("path", "payload", "status", "error"),
    [
        (f"/v1/promotions/{PROMO_ID}/explain", None, 404, "promotion_not_found"),
        ("/v1/promotions/not-a-uuid/explain", None, 422, "invalid_request"),
        (f"/v1/promotions/{PROMO_ID}/explain", {"question": "x" * 501}, 422, "invalid_request"),
    ],
)
def test_explain_errors(
    api: TestClient, path: str, payload: dict[str, str] | None, status: int, error: str
) -> None:
    response = api.post(path, json=payload)
    assert response.status_code == status
    assert response.json()["error"] == error


def test_explanation_example_matches_the_schema() -> None:
    from hisba_ai.entrypoints.api.docs import explanation_example
    from hisba_ai.entrypoints.api.schemas import PromotionExplanationOut

    example = PromotionExplanationOut.model_validate(explanation_example())
    assert example.answer_source.value == "ai"
    assert example.verdict.value == "violation"
