"""Text corrections that should not be sent to MT as an unverified R4 voice turn.

Never count this policy decision as a correctly detected speaker event. A single
speaker can also correct a medication or procedure. No transcript is stored.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from src.pipeline.medical_terms.mt_terms import source_drugs


@dataclass(frozen=True)
class ClinicalHold:
    code: str
    message: str


_DOSE = ClinicalHold("r4_dose_conflict", "Liều lượng chưa thống nhất. Mời nhắc lại riêng liều đúng.")
_DRUG = ClinicalHold("r4_medicine_conflict", "Tên thuốc có thể vừa được sửa. Mời đọc lại riêng tên thuốc.")
_POLARITY = ClinicalHold("r4_status_conflict", "Có thông tin trái ngược. Mời xác nhận lại từng ý.")
_RECHECK = ClinicalHold("r4_recheck", "Chưa rõ có cần kiểm tra lại. Mời nhắc lại riêng phần xác nhận.")

# A correction alone is common in unrelated scheduling or wayfinding requests.
# Look for medication or an asserted clinical status alongside it. Do not rely
# on punctuation or casing, which some recognizers do not produce.
_MEDICINE = re.compile(
    r"\b(?:thuốc|toa|kê đơn|kháng sinh|dược phẩm|biệt dược|đơn kê|đơn ghi|"
    r"medicines?|medications?|drugs?|prescriptions?|prescribed|antibiotics?|pharmacy)\b"
)
_STATUS = re.compile(
    r"\b(?:tiêm|chích|dị ứng|đo (?:huyết áp|mạch|nhiệt độ|đường huyết)|"
    r"vắc xin|xét nghiệm|truyền dịch|uống (?:thuốc|liều|cữ|cử|cứ)|"
    r"pulse|blood (?:pressure|sugar)|vaccin\w+|inject\w*|allerg\w+|"
    r"tablets?|doses?|medications?|pills?)\b"
)
_QUANTITY = re.compile(
    r"\b(?:\d+(?:[.,]\d+)?|nửa|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|trăm|"
    r"half|one|two|three|four|five|six|seven|eight|nine|ten|hundred)\s*"
    r"(?P<unit>viên|gói|giọt|ống|liều|đơn vị|muỗng|thìa|mi ?li ?gam|mi ?li ?l[íi]t|"
    r"mcg|mg|ml|µg|milligrams?|millilit(?:er|re)s?|pills?|tablets?|capsules?|drops?|units?|doses?)\b"
)
_CORRECTION = re.compile(
    r"\b(?:không (?:đúng|phải đâu|phải vậy)|chứ không|mới đúng|nói nhầm|nhớ nhầm|"
    r"nhầm rồi|khoan (?:đã|khoan)|đính chính|chưa đâu|phải là|sửa lại|"
    r"wait no|no (?:actually|wait|look|it should|that(?:'s| is))|hold on|stop right there|"
    r"i meant|i mean|that(?:'s| is) (?:wrong|incorrect|too much)|different (?:name|ending)|"
    r"rather than|instead of|not correct)\b"
)
_AFFIRM = re.compile(
    r"\b(?:(?:đã|vừa|từng) (?:được |bị |có )?(?:đo|tiêm|chích|uống|dị ứng|xét nghiệm)|"
    r"có (?:bị )?dị ứng|already (?:had|got|checked|took|received|measured)|"
    r"did (?:take|receive|have)|does have|is allergic|has an allergy)\b"
)
_DENY = re.compile(
    r"\b(?:(?:chưa|không) (?:hề |được |có |bị )?(?:đo|tiêm|chích|uống|dị ứng|xét nghiệm)|"
    r"chưa đâu|chưa hề|skipped|not yet|never (?:had|took)|no (?:known )?allerg\w+|"
    r"(?:not|haven't|hasn't|didn't) (?:take|taken|allergic|receive|checked))\b"
)
_CONTRAST = re.compile(r"\b(?:không|not|no|wrong|only|chỉ|hay|or)\b")
_SKIP = re.compile(r"\b(?:bỏ qua|khỏi kiểm tra|skip|omit|no need to check)\b")
_REVIEW = re.compile(r"\b(?:đối chiếu|xác nhận lại|kiểm tra lại|verify|double check|recheck)\b")


def clinical_hold(transcript: str) -> ClinicalHold | None:
    """Detect conflicting clinical content in a recognized Vietnamese or English turn."""
    normalized = unicodedata.normalize("NFKC", transcript).casefold().replace("’", "'")
    text = re.sub(r"(?<!\d)[.,]|[.,](?!\d)|[^\w'.,]+", " ", normalized)
    text = " ".join(text.split())
    if not text:
        return None
    status = _STATUS.search(text)
    affirmative, negative = _AFFIRM.search(text), _DENY.search(text)
    if status and affirmative and negative:
        return _POLARITY
    correction = _CORRECTION.search(text)
    quantities = list(_QUANTITY.finditer(text))
    # An adjacent change of dose is ambiguous even if ASR lost "no". Two doses
    # at different scheduled times are not a correction without another cue.
    for a, b in zip(quantities, quantities[1:]):
        if (a["unit"].rstrip("s") == b["unit"].rstrip("s") and a[0] != b[0]
                and (not text[a.end():b.start()].strip() or _CONTRAST.search(text[a.end():b.start()]))):
            return _DOSE
    if quantities and correction:
        return _DOSE
    # A vital sign may be mentioned incidentally in an appointment reschedule.
    # Require a clinical assertion or denial, not just the name of a test.
    if status and correction and (affirmative or negative):
        return _POLARITY
    # A conflicting instruction about whether to skip verification may remain
    # even when the ASR lost a short spoken objection. Keep this reason distinct.
    if (affirmative or negative) and _SKIP.search(text) and _REVIEW.search(text):
        return _RECHECK
    if not correction and not _CONTRAST.search(text):
        return None
    if correction and _MEDICINE.search(text):
        return _DRUG
    # Also cover corrections where both generic drug names occur without the
    # word "medicine". Use the app's existing bilingual lexicon.
    known = source_drugs(text, "vi")
    if (correction and known) or (len(known) >= 2 and _CONTRAST.search(text)):
        return _DRUG
    return None
