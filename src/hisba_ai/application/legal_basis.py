"""The legal provisions a promotion check relates to, and what each means for one result.

Chosen by code, never by the model: the model may only cite what is listed here (it receives it
in its facts), so it cannot invent a law, an article or a penalty. Every ``requirement`` was
checked against the text on lex.uz (2026-12-03); where only an article's title could be
verified, the requirement says no more than the title.

Wording stays careful (AGENTS.md rule 8): an assessment says how the *observed prices* relate to
a requirement ("mos kelmaydi", "belgilari bo'lishi mumkin"); the final legal assessment belongs
to the competent authority. Uzbek (Latin), like ``report_text_uz``.
"""

from dataclasses import dataclass

from hisba_ai.domain.verdict import Verdict


@dataclass(frozen=True, slots=True)
class LegalProvision:
    code: str
    act: str  # the act, with its date and number
    provision: str  # the article / chapter
    requirement: str  # what it says, faithful to the text
    url: str
    cite_as: str  # short name for running text


@dataclass(frozen=True, slots=True)
class LegalAssessment:
    provision: LegalProvision
    assessment: str  # how this result relates to the requirement


THIRTY_DAY_RULE = LegalProvision(
    code="vmq_662_retail_rules",
    act="Vazirlar Mahkamasining 2025-yil 21-oktabrdagi 662-son qarori",
    provision="Chakana savdo qoidalari, XVII⁴ bob (rag'batlantiruvchi aksiya va chegirmalar)",
    requirement=(
        "Chegirmadan oldingi narx chegirma e'lon qilingunga qadar oxirgi 30 kundagi eng past "
        "narx bo'lishi lozim (qishloq xo'jaligi mahsulotlari bundan mustasno). Narxlarni sun'iy "
        "ravishda oshirib, keyin chegirma sifatida ko'rsatib iste'molchilarni chalg'itish "
        "taqiqlanadi. Sotuvchi oxirgi 30 kunlik narxlar hisobini yuritishi va eng past narxni "
        "tasdiqlovchi hujjatlar bilan asoslashi shart."
    ),
    url="https://lex.uz/uz/docs/-7782935#-7785971",
    cite_as="Vazirlar Mahkamasining 662-son qarori (Chakana savdo qoidalari, XVII⁴ bob)",
)
CONSUMER_INFORMATION = LegalProvision(
    code="consumer_law_art_6",
    act="«Iste'molchilarning huquqlarini himoya qilish to'g'risida»gi Qonun "
    "(1996-yil 26-apreldagi 221-I-son)",
    provision="6-modda. Tovar (ish, xizmat)lar to'g'risidagi ma'lumot",
    requirement=(
        "Sotuvchi tovar haqida o'z vaqtida zarur, to'g'ri va tushunarli ma'lumot berishi shart; "
        "bu ma'lumotga tovarning narxi va sotib olish shartlari kiradi."
    ),
    url="https://lex.uz/docs/-4704#-4762",
    cite_as="Iste'molchilarning huquqlarini himoya qilish to'g'risidagi Qonun, 6-modda",
)
CONSUMER_REMEDIES = LegalProvision(
    code="consumer_law_art_7",
    act=CONSUMER_INFORMATION.act,
    provision=(
        "7-modda. Tovar (ish, xizmat) haqida noto'g'ri ma'lumot berilgan taqdirda "
        "iste'molchining huquqlari"
    ),
    requirement=(
        "Tovar haqida noto'g'ri yoki yetarli darajada to'liq bo'lmagan ma'lumot berilganda "
        "iste'molchining huquqlarini belgilaydi."
    ),
    url="https://lex.uz/docs/-4704#-4776",
    cite_as="Iste'molchilarning huquqlarini himoya qilish to'g'risidagi Qonun, 7-modda",
)
MISLEADING_ADVERTISING = LegalProvision(
    code="advertising_law_art_5",
    act="«Reklama to'g'risida»gi Qonun (2022-yil 7-iyundagi O'RQ-776-son)",
    provision="5-modda. Asosiy tushunchalar",
    requirement=(
        "Noto'g'ri (insofsiz, bila turib yolg'on) reklama: reklamadan foydalanuvchilarni "
        "chalg'itadigan yoki chalg'itishi mumkin bo'lgan reklama."
    ),
    url="https://lex.uz/uz/docs/-6052631#-6052778",
    cite_as="Reklama to'g'risidagi Qonun, 5-modda",
)
E_COMMERCE_INFORMATION = LegalProvision(
    code="e_commerce_law_art_9_10",
    act="«Elektron tijorat to'g'risida»gi Qonun (2022-yil 29-sentabrdagi O'RQ-792-son)",
    provision="9-modda (sotuvchining majburiyatlari) va 10-modda (xaridorning huquqlari)",
    requirement=(
        "Sotuvchi tovar haqida to'liq axborot taqdim etishi shart; xaridor tovar va sotib olish "
        "shartlari haqida to'liq axborot olish huquqiga ega."
    ),
    url="https://lex.uz/docs/6213382#6221135",
    cite_as="Elektron tijorat to'g'risidagi Qonun, 9 va 10-moddalar",
)
UNFAIR_COMPETITION = LegalProvision(
    code="competition_law_art_21",
    act="«Raqobat to'g'risida»gi Qonun (2023-yil 3-iyuldagi O'RQ-850-son)",
    provision="21-modda. Insofsiz raqobatni taqiqlash",
    requirement=(
        "Insofsiz raqobat taqiqlanadi. Insofsiz raqobat: qonunchilikka va ish muomalasi "
        "odatlariga zid, raqobatchilarning manfaatlariga zarar yetkazadigan yoki yetkazishi "
        "mumkin bo'lgan harakat (4-modda)."
    ),
    url="https://lex.uz/uz/docs/6518381#6519882",
    cite_as="Raqobat to'g'risidagi Qonun, 21-modda",
)

PROVISIONS = (
    THIRTY_DAY_RULE,
    CONSUMER_INFORMATION,
    CONSUMER_REMEDIES,
    MISLEADING_ADVERTISING,
    E_COMMERCE_INFORMATION,
    UNFAIR_COMPETITION,
)

_RAISED = (
    " Aksiyadan oldin narx ko'tarilgani narxlarni sun'iy oshirish taqiqi bo'yicha alohida "
    "tekshirishni talab qiladi."
)


def legal_basis(verdict: Verdict, *, price_raised: bool = False) -> tuple[LegalAssessment, ...]:
    """The provisions that matter for ``verdict``, most relevant first.

    ``price_raised``: hisba-main saw the price go up right before the promotion.
    """
    raised = _RAISED if price_raised else ""
    match verdict:
        case Verdict.VIOLATION:
            return (
                LegalAssessment(
                    THIRTY_DAY_RULE,
                    "Sayt narxlariga ko'ra ko'rsatilgan eski narx aksiyadan oldingi 30 kundagi "
                    "eng past narxdan yuqori, ya'ni bu talabga mos kelmaydi." + raised,
                ),
                LegalAssessment(
                    CONSUMER_INFORMATION,
                    "Haqiqatdan yuqori ko'rsatilgan eski narx xaridorga narx haqida to'g'ri "
                    "ma'lumot berilmaganini ko'rsatishi mumkin.",
                ),
                LegalAssessment(
                    CONSUMER_REMEDIES,
                    "Ma'lumot noto'g'ri deb topilsa, xaridor shu moddada belgilangan "
                    "huquqlardan foydalanishi mumkin.",
                ),
                LegalAssessment(
                    MISLEADING_ADVERTISING,
                    "Haqiqiy chegirmadan katta ko'rsatilgan chegirma xaridorni chalg'itishi "
                    "mumkin bo'lgan reklama belgilariga ega bo'lishi mumkin.",
                ),
                LegalAssessment(
                    E_COMMERCE_INFORMATION,
                    "Mahsulot onlayn sotilgan, shuning uchun narx haqidagi axborot to'liq va "
                    "to'g'ri bo'lishi kerak edi.",
                ),
                LegalAssessment(
                    UNFAIR_COMPETITION,
                    "Bunday chegirma narxni halol ko'rsatgan raqobatchilarga nisbatan ustunlik "
                    "berishi mumkin; insofsiz raqobat bor-yo'qligini vakolatli organ baholaydi.",
                ),
            )
        case Verdict.COMPLIANT:
            return (
                LegalAssessment(
                    THIRTY_DAY_RULE,
                    "Sayt narxlariga ko'ra ko'rsatilgan eski narx aksiyadan oldingi 30 kundagi "
                    "eng past narxdan oshmaydi, talab bajarilgan." + raised,
                ),
                LegalAssessment(
                    CONSUMER_INFORMATION,
                    "Narx haqidagi ma'lumot saytda kuzatilgan narxlarga mos keladi.",
                ),
            )
        case Verdict.INSUFFICIENT_DATA:
            return (
                LegalAssessment(
                    THIRTY_DAY_RULE,
                    "Aksiyadan oldingi 30 kunlik narx tarixi to'liq emas, shuning uchun talab "
                    "bajarilganini aniqlab bo'lmaydi. Sotuvchi 30 kunlik narxlar hisobini "
                    "yuritishi va eng past narxni hujjatlar bilan asoslashi shart, shuning uchun "
                    "xaridor undan shu dalillarni so'rashi mumkin." + raised,
                ),
            )
        case Verdict.NOT_REGULATED:
            return (
                LegalAssessment(
                    THIRTY_DAY_RULE,
                    "Mahsulot toifasi 30 kunlik eng past narx talabi doirasiga kirmaydi "
                    "(masalan, qishloq xo'jaligi mahsulotlari).",
                ),
            )
        case _:
            return ()
