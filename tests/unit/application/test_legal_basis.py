import pytest

from hisba_ai.application.answer_guard import unknown_amounts
from hisba_ai.application.legal_basis import (
    CONSUMER_INFORMATION,
    PROVISIONS,
    THIRTY_DAY_RULE,
    UNFAIR_COMPETITION,
    legal_basis,
)
from hisba_ai.domain.ports import JsonValue
from hisba_ai.domain.verdict import Verdict


def test_violation_cites_every_provision_thirty_day_rule_first() -> None:
    items = legal_basis(Verdict.VIOLATION)
    assert [i.provision for i in items] == list(PROVISIONS)
    assert items[0].provision is THIRTY_DAY_RULE
    assert "talabga mos kelmaydi" in items[0].assessment
    # Careful wording: competition is for the authority to judge.
    competition = next(i for i in items if i.provision is UNFAIR_COMPETITION)
    assert "vakolatli organ baholaydi" in competition.assessment


def test_price_raise_is_pointed_out() -> None:
    plain = legal_basis(Verdict.VIOLATION)[0].assessment
    raised = legal_basis(Verdict.VIOLATION, price_raised=True)[0].assessment
    assert raised.startswith(plain)
    assert "sun'iy oshirish" in raised


@pytest.mark.parametrize(
    ("verdict", "provisions"),
    [
        (Verdict.COMPLIANT, [THIRTY_DAY_RULE, CONSUMER_INFORMATION]),
        (Verdict.INSUFFICIENT_DATA, [THIRTY_DAY_RULE]),
        (Verdict.NOT_REGULATED, [THIRTY_DAY_RULE]),
        (Verdict.NO_PROMOTION, []),
        (Verdict.PRODUCT_NOT_FOUND, []),
        (Verdict.AMBIGUOUS_PRODUCT, []),
    ],
)
def test_provisions_per_verdict(verdict: Verdict, provisions: list[object]) -> None:
    assert [i.provision for i in legal_basis(verdict)] == provisions


def test_insufficient_data_tells_the_buyer_what_to_ask_for() -> None:
    [item] = legal_basis(Verdict.INSUFFICIENT_DATA)
    assert "dalillarni so'rashi mumkin" in item.assessment


def test_every_provision_links_to_lex_uz() -> None:
    assert all(p.url.startswith("https://lex.uz/") for p in PROVISIONS)
    assert len({p.code for p in PROVISIONS}) == len(PROVISIONS)


def test_years_and_numbers_of_cited_acts_pass_the_guard() -> None:
    facts: dict[str, JsonValue] = {
        "legal_basis": [
            {"act": item.provision.act, "provision": item.provision.provision}
            for item in legal_basis(Verdict.VIOLATION)
        ]
    }
    answer = (
        "Vazirlar Mahkamasining 2025-yil 21-oktabrdagi 662-son qarori va 1996-yil "
        "26-apreldagi 221-I-son Qonun, O'RQ-850 (2023) talablariga ko'ra."
    )
    assert unknown_amounts(answer, facts) == set()
    assert unknown_amounts("1999-yilgi qonun", facts) == {1999}
