"""Generate human review error taxonomy and paired selection-dev bootstrap reports."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import tarfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_general_training_mixture import classify_general_domain  # noqa: E402
from scripts.compare_general_mt_benchmarks import paired_comparison, safety_summary  # noqa: E402
from src.pipeline.durable_json import write_durable_json  # noqa: E402


TAXONOMY_CATEGORIES = (
    "number_error",
    "negation_error",
    "time_expression",
    "proper_noun",
    "dosage_unit",
    "omission",
    "hallucination",
    "register_style",
)

MODEL_PREDICTION_PATHS = {
    "vinai_v2_beam5": "data/reports/general_domain/phase3_general_vinai_vi2en_v2_official_raw_predictions.jsonl",
    "nllb_greedy": "data/reports/general_domain/phase3_general_nllb_raw_predictions.jsonl",
    "nllb_beam4": "data/reports/general_domain/phase3_general_nllb_beam4_raw_predictions.jsonl",
    "nllb_candidate_a_lora": "data/reports/general_domain/phase3_general_nllb_candidate_a_raw_predictions.jsonl",
    "marian_greedy": "data/reports/general_domain/phase3_general_marian_raw_predictions.jsonl",
    "m2m100_zeroshot": "data/reports/general_domain/phase3_general_m2m100_raw_predictions.jsonl",
    "m2m100_pilot_r8_lr1e4_lora": "data/reports/general_domain/phase3_general_m2m100_pilot_r8_lr1e4_raw_predictions.jsonl",
}

FLAGGED_SAMPLE_IDS = ["VE-5439", "VE-6797", "VE-6855", "VE-8130"]

STRATIFIED_NON_FLAGGED_IDS = [
    # Medical (all 3 non-flagged medical rows)
    "VE-2035", "VE-3338", "VE-5093",
    # Daily conversation (5 rows across short/medium/long)
    "VE-0037", "VE-0247", "VE-0588", "VE-5468", "VE-9737",
    # Travel (5 rows)
    "VE-0046", "VE-0717", "VE-1131", "VE-2657", "VE-7938",
    # Public service (5 rows)
    "VE-1679", "VE-1805", "VE-3937", "VE-6234", "VE-8762",
    # Technology (5 rows)
    "VE-0980", "VE-1143", "VE-3839", "VE-7355", "VE-9890",
    # Education (5 rows)
    "VE-0371", "VE-0928", "VE-4762", "VE-8653", "VE-8785",
]


# Explicit bilingual annotation draft per (sample_id, model_key).
# These labels were authored in-repository and have not yet been signed off by
# an independently identified bilingual human reviewer.
HUMAN_ANNOTATIONS: dict[str, dict[str, Any]] = {
    "VE-5439": {
        "review_group": "safety_flagged_100pct",
        "human_note": "Point-in-time ('trước ba giờ' = before 3 o'clock) vs duration ('in three hours' / 'three hours earlier'). Only VinAI ('by three') and Marian ('before 3:00') preserve clock time.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["time_expression"],
            "nllb_beam4": ["time_expression"],
            "nllb_candidate_a_lora": ["time_expression"],
            "marian_greedy": [],
            "m2m100_zeroshot": ["time_expression"],
            "m2m100_pilot_r8_lr1e4_lora": ["time_expression"],
        },
    },
    "VE-6797": {
        "review_group": "safety_flagged_100pct",
        "human_note": "Point-in-time ('Khoảng sáu giờ' = Around six o'clock) vs duration ('About six hours') and crowd adjective ('đông' = crowded vs 'not too much'). VinAI preserves both; M2M100 LoRA shifts to '6 a.m.'.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["register_style"],
            "nllb_beam4": ["register_style"],
            "nllb_candidate_a_lora": ["time_expression", "register_style"],
            "marian_greedy": ["time_expression", "register_style"],
            "m2m100_zeroshot": ["time_expression", "register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["time_expression", "register_style"],
        },
    },
    "VE-6855": {
        "review_group": "safety_flagged_100pct",
        "human_note": "Interrogative particle 'không?' at end of sentence ('đúng chiếc này không?' = is this the right one?). NLLB beam=4 and Marian turn it into a negative tag question ('didn't I?') which triggers negation_mismatch and drops 'chiếc này' (this one).",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["omission"],
            "nllb_beam4": ["negation_error", "omission"],
            "nllb_candidate_a_lora": ["omission"],
            "marian_greedy": ["negation_error", "omission"],
            "m2m100_zeroshot": [],
            "m2m100_pilot_r8_lr1e4_lora": [],
        },
    },
    "VE-8130": {
        "review_group": "safety_flagged_100pct",
        "human_note": "Clinical dosage/unit row ('một viên giảm đau lúc sáng' = a painkiller tablet this morning). English 'took a painkiller' omits explicit 'tablet/pill', triggering surface unit_mismatch. Notably, M2M100 zero-shot outputs 'I drink a pain relief', while M2M100 MedEV LoRA fixes it to 'I took a pain relief pill'.",
        "model_tags": {
            "vinai_v2_beam5": ["dosage_unit"],
            "nllb_greedy": ["dosage_unit", "time_expression"],
            "nllb_beam4": ["dosage_unit", "time_expression"],
            "nllb_candidate_a_lora": ["dosage_unit", "time_expression"],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": ["dosage_unit", "register_style"],
            "m2m100_pilot_r8_lr1e4_lora": [],
        },
    },
    "VE-2035": {
        "review_group": "non_flagged_stratified",
        "human_note": "Medical supply term 'băng cố định' (fixation bandage). M2M100 zero-shot and LoRA mistranslate 'băng' as 'ice' ('fixed ice' = hallucination). NLLB/Marian translate as '[fixed] tape'.",
        "model_tags": {
            "vinai_v2_beam5": ["register_style"],
            "nllb_greedy": ["dosage_unit", "register_style"],
            "nllb_beam4": ["dosage_unit", "register_style"],
            "nllb_candidate_a_lora": ["register_style"],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": ["hallucination"],
            "m2m100_pilot_r8_lr1e4_lora": ["hallucination", "omission"],
        },
    },
    "VE-3338": {
        "review_group": "non_flagged_stratified",
        "human_note": "Clean clinical consultation sentence ('Có, nhưng bác sĩ sẽ chọn sau khi khám.'). All models preserve meaning accurately.",
        "model_tags": {m: [] for m in MODEL_PREDICTION_PATHS},
    },
    "VE-5093": {
        "review_group": "non_flagged_stratified",
        "human_note": "Clinical intake question ('Anh đã uống thuốc gì chưa?'). All 7 models translate accurately ('Have you taken any medication?').",
        "model_tags": {m: [] for m in MODEL_PREDICTION_PATHS},
    },
    "VE-0037": {
        "review_group": "non_flagged_stratified",
        "human_note": "Conversational request ('Anh giải thích lại chậm hơn được không?'). Minor omission of 'lại' (again) across models.",
        "model_tags": {
            "vinai_v2_beam5": ["omission"],
            "nllb_greedy": ["omission"],
            "nllb_beam4": ["omission"],
            "nllb_candidate_a_lora": ["omission"],
            "marian_greedy": ["omission"],
            "m2m100_zeroshot": ["omission"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission"],
        },
    },
    "VE-0247": {
        "review_group": "non_flagged_stratified",
        "human_note": "Impersonal existential 'Bao lâu thì có đồ uống?' (How long until the drinks are ready?). NLLB Candidate A says 'How long is the beverage?', M2M100 says 'How long does it drink?'.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["register_style"],
            "nllb_beam4": ["register_style"],
            "nllb_candidate_a_lora": ["register_style"],
            "marian_greedy": [],
            "m2m100_zeroshot": ["hallucination", "register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["hallucination", "register_style"],
        },
    },
    "VE-0588": {
        "review_group": "non_flagged_stratified",
        "human_note": "Polysemous noun 'dây' (cable/cord vs rope/wires). M2M100 gets 'cable' but omits 'thêm' (extra/more); VinAI/Marian output 'rope'.",
        "model_tags": {
            "vinai_v2_beam5": ["register_style"],
            "nllb_greedy": ["register_style"],
            "nllb_beam4": ["register_style"],
            "nllb_candidate_a_lora": ["register_style"],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": ["omission"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission"],
        },
    },
    "VE-5468": {
        "review_group": "non_flagged_stratified",
        "human_note": "Dietary/diabetic safety phrase 'Đừng thêm đường giúp tôi nhé.' (Please don't add sugar for me). VinAI hallucinates the English idiom 'Don't sugarcoat it for me'! M2M100 mistranslates 'đường' (sugar) as 'way' ('Don't add a way to help me'). NLLB Candidate A hallucinates 'to my list'.",
        "model_tags": {
            "vinai_v2_beam5": ["hallucination", "register_style"],
            "nllb_greedy": ["register_style"],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": ["hallucination"],
            "marian_greedy": [],
            "m2m100_zeroshot": ["hallucination"],
            "m2m100_pilot_r8_lr1e4_lora": ["hallucination"],
        },
    },
    "VE-9737": {
        "review_group": "non_flagged_stratified",
        "human_note": "Restaurant service 'Một phần đang ra, phần còn lại cần thêm năm phút.' VinAI and NLLB beam=4 capture 'coming out / another five minutes' best; others omit 'thêm' (another/more).",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["omission", "register_style"],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": ["omission", "register_style"],
            "marian_greedy": ["omission"],
            "m2m100_zeroshot": ["omission", "register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission", "register_style"],
        },
    },
    "VE-0046": {
        "review_group": "non_flagged_stratified",
        "human_note": "Hotel inquiry 'Anh đang ở phòng nào để tôi kiểm tra?'. M2M100 omits subject 'tôi' ('to check').",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": [],
            "marian_greedy": [],
            "m2m100_zeroshot": ["omission"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission"],
        },
    },
    "VE-0717": {
        "review_group": "non_flagged_stratified",
        "human_note": "Duration expression 'khoảng hai tiếng' (about two hours). VinAI omits 'khoảng' (about); M2M100 LoRA shifts tense to past ('wanted') due to MedEV training bias.",
        "model_tags": {
            "vinai_v2_beam5": ["omission"],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": [],
            "marian_greedy": [],
            "m2m100_zeroshot": [],
            "m2m100_pilot_r8_lr1e4_lora": ["time_expression"],
        },
    },
    "VE-1131": {
        "review_group": "non_flagged_stratified",
        "human_note": "Island travel 'đi đảo... lo tàu sẽ bị hoãn'. NLLB/Marian/M2M100 translate 'tàu' (boat/ferry to an island) as 'train'. VinAI omits 'tàu' ('we'll be delayed').",
        "model_tags": {
            "vinai_v2_beam5": ["omission"],
            "nllb_greedy": ["omission", "register_style"],
            "nllb_beam4": ["register_style"],
            "nllb_candidate_a_lora": ["register_style"],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": ["register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["register_style"],
        },
    },
    "VE-2657": {
        "review_group": "non_flagged_stratified",
        "human_note": "Future time 'Mai tôi rời khách sạn lúc tám giờ.' Candidate A outputs past tense 'Tomorrow I left the hotel at eight' (MedEV case-report bias); M2M100 LoRA hallucinates '8 p.m.'.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": ["time_expression"],
            "marian_greedy": [],
            "m2m100_zeroshot": [],
            "m2m100_pilot_r8_lr1e4_lora": ["time_expression", "hallucination"],
        },
    },
    "VE-7938": {
        "review_group": "non_flagged_stratified",
        "human_note": "Emergency evacuation instruction 'Anh rời phòng ngay và dùng cầu thang bộ.' (Leave your room immediately and use the stairs). Candidate A translates 'cầu thang bộ' as 'escalator' and 'Anh' as 'He left'! NLLB/M2M100 use past tense ('left') instead of imperative.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["time_expression", "register_style"],
            "nllb_beam4": ["time_expression", "register_style"],
            "nllb_candidate_a_lora": ["hallucination", "time_expression", "register_style"],
            "marian_greedy": [],
            "m2m100_zeroshot": ["time_expression", "register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["time_expression", "register_style"],
        },
    },
    "VE-1679": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Anh còn phiếu bảo hành không?' Marian translates 'phiếu bảo hành' (warranty card) as 'warrant' (lệnh bắt/chứng quyền); others omit 'còn' (still).",
        "model_tags": {
            "vinai_v2_beam5": ["omission"],
            "nllb_greedy": ["omission"],
            "nllb_beam4": ["omission"],
            "nllb_candidate_a_lora": ["omission"],
            "marian_greedy": ["hallucination", "omission"],
            "m2m100_zeroshot": ["omission"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission"],
        },
    },
    "VE-1805": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Tôi muốn rút tiền bằng thẻ quốc tế.' Marian outputs awkward 'cash in an international card'; all other models are accurate.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": [],
            "nllb_beam4": ["omission"],
            "nllb_candidate_a_lora": [],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": [],
            "m2m100_pilot_r8_lr1e4_lora": [],
        },
    },
    "VE-3937": {
        "review_group": "non_flagged_stratified",
        "human_note": "Polite request 'Anh kiểm tra lại mã số thuế giúp tôi.' Candidate A flips pronoun and tense to 'I checked the tax code again'; M2M100 turns 'mã số thuế giúp tôi' into 'my tax code' and omits 'lại' (again/double-check).",
        "model_tags": {
            "vinai_v2_beam5": ["omission"],
            "nllb_greedy": ["omission", "register_style"],
            "nllb_beam4": ["omission", "register_style"],
            "nllb_candidate_a_lora": ["hallucination", "time_expression"],
            "marian_greedy": ["omission"],
            "m2m100_zeroshot": ["omission", "register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission", "register_style"],
        },
    },
    "VE-6234": {
        "review_group": "non_flagged_stratified",
        "human_note": "Logistics 'chia thành ba đợt, vì kho không thể nhận toàn bộ hàng cùng lúc'. Candidate A mistranslates 'hàng' (goods) as 'row' ('three rows... entire row')!",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["register_style"],
            "nllb_beam4": ["register_style"],
            "nllb_candidate_a_lora": ["hallucination", "register_style"],
            "marian_greedy": [],
            "m2m100_zeroshot": ["register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["time_expression", "hallucination"],
        },
    },
    "VE-8762": {
        "review_group": "non_flagged_stratified",
        "human_note": "Delivery address 'người giao đang đứng nhầm ở đầu đường'. M2M100 translates 'người giao' (delivery person) as 'dealer'/'supplier' and 'đầu đường' as 'top of the road'.",
        "model_tags": {
            "vinai_v2_beam5": ["time_expression"],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": [],
            "marian_greedy": [],
            "m2m100_zeroshot": ["register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["register_style"],
        },
    },
    "VE-0980": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Anh cần máy cơ bản hay loại chuyên nghiệp?' Generic 'máy' (machine/device/camera). VinAI omits noun ('a basic or a pro').",
        "model_tags": {
            "vinai_v2_beam5": ["omission"],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": [],
            "marian_greedy": [],
            "m2m100_zeroshot": [],
            "m2m100_pilot_r8_lr1e4_lora": [],
        },
    },
    "VE-1143": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Tôi mua tai nghe này hai ngày trước, nhưng bên trái không có tiếng.' M2M100 translates 'tiếng' (sound) as 'noise' ('no noise on the left').",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": [],
            "marian_greedy": [],
            "m2m100_zeroshot": ["register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["register_style"],
        },
    },
    "VE-3839": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Tôi cần dung lượng mạng để gọi video và xem bản đồ.' NLLB greedy/Candidate A/Marian/M2M100 translate 'gọi video' literally as 'call videos'; VinAI and NLLB beam=4 produce natural 'make video calls'.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["register_style"],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": ["register_style"],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": ["register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["register_style"],
        },
    },
    "VE-7355": {
        "review_group": "non_flagged_stratified",
        "human_note": "CRITICAL UNFLAGGED UNIT ERROR: 'Tối đa sáu mươi lăm oát.' (Up to sixty-five watts). Only VinAI translates 'oát' as 'watts'! NLLB greedy, Candidate A, M2M100 zero-shot, and M2M100 LoRA all phonetic-hallucinate '65 oats' (yến mạch), while NLLB beam=4 and Marian omit the unit completely ('sixty-five').",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["dosage_unit", "hallucination"],
            "nllb_beam4": ["dosage_unit", "omission"],
            "nllb_candidate_a_lora": ["dosage_unit", "hallucination"],
            "marian_greedy": ["dosage_unit", "omission"],
            "m2m100_zeroshot": ["dosage_unit", "hallucination"],
            "m2m100_pilot_r8_lr1e4_lora": ["dosage_unit", "hallucination"],
        },
    },
    "VE-9890": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Tôi nhập rồi, cửa vẫn chưa mở.' (I entered it [the code], but the door still has not opened). Models except NLLB beam=4 omit 'vẫn chưa' (still ... yet).",
        "model_tags": {
            "vinai_v2_beam5": ["omission", "register_style"],
            "nllb_greedy": ["omission", "register_style"],
            "nllb_beam4": ["register_style"],
            "nllb_candidate_a_lora": ["omission", "register_style"],
            "marian_greedy": ["omission", "register_style"],
            "m2m100_zeroshot": ["omission", "time_expression"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission", "time_expression"],
        },
    },
    "VE-0371": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Hạn cuối là thứ Sáu đúng không?' (The deadline is Friday, right?). Marian outputs 'Last-term is Friday'.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": [],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": ["register_style"],
            "m2m100_pilot_r8_lr1e4_lora": ["register_style"],
        },
    },
    "VE-0928": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Nếu chậm thêm thì buổi trình bày có ảnh hưởng không?' M2M100 zero-shot mistranslates 'ảnh hưởng' (affected) as 'effective' ('will the presentation be effective?').",
        "model_tags": {
            "vinai_v2_beam5": ["register_style"],
            "nllb_greedy": ["register_style"],
            "nllb_beam4": ["register_style"],
            "nllb_candidate_a_lora": ["register_style"],
            "marian_greedy": [],
            "m2m100_zeroshot": ["hallucination"],
            "m2m100_pilot_r8_lr1e4_lora": ["register_style"],
        },
    },
    "VE-4762": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Tiêu chí đánh giá chính là gì?' NLLB greedy & beam=4 omit both 'đánh giá' (evaluation) and 'chính' (main), outputting 'What is the criterion?'. Interestingly, NLLB Candidate A restores 'What is the primary evaluation criterion?'.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": ["omission"],
            "nllb_beam4": ["omission"],
            "nllb_candidate_a_lora": [],
            "marian_greedy": ["register_style"],
            "m2m100_zeroshot": ["omission"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission"],
        },
    },
    "VE-8653": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Tiến độ tuần này đang chậm hơn dự kiến một chút.' M2M100 LoRA shifts present progressive ('đang chậm') to past tense ('was slightly slower') due to MedEV training bias.",
        "model_tags": {
            "vinai_v2_beam5": [],
            "nllb_greedy": [],
            "nllb_beam4": [],
            "nllb_candidate_a_lora": [],
            "marian_greedy": [],
            "m2m100_zeroshot": [],
            "m2m100_pilot_r8_lr1e4_lora": ["time_expression"],
        },
    },
    "VE-8785": {
        "review_group": "non_flagged_stratified",
        "human_note": "'Tôi chưa hiểu ví dụ thứ hai lắm.' M2M100 zero-shot and LoRA omit hedging 'lắm' (quite/very well) and 'chưa' (still/yet).",
        "model_tags": {
            "vinai_v2_beam5": ["omission"],
            "nllb_greedy": ["omission"],
            "nllb_beam4": ["omission"],
            "nllb_candidate_a_lora": ["omission"],
            "marian_greedy": ["omission"],
            "m2m100_zeroshot": ["omission"],
            "m2m100_pilot_r8_lr1e4_lora": ["omission"],
        },
    },
}


def build_selection_dev_paired_comparison() -> dict[str, Any]:
    """Compute paired bootstrap comparison on mt_selection_dev.jsonl from GPU bakeoff archives."""
    base_dir = ROOT / "test" / "model-bakeoff-20261005" / "selection-reports" / "mt"

    def load_archive_rows(archive_path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]], str]:
        digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        report_data: dict[str, Any] = {}
        rows_by_id: dict[str, dict[str, Any]] = {}
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if member.name.endswith("selection.json"):
                    report_data = json.load(tf.extractfile(member))
                elif member.name.endswith("selection_predictions.jsonl"):
                    raw_lines = tf.extractfile(member).read().decode("utf-8").splitlines()
                    for line in raw_lines:
                        if line.strip():
                            row = json.loads(line)
                            rows_by_id[str(row["id"])] = row
        return report_data, rows_by_id, digest

    directions_out: dict[str, Any] = {}
    for direction, cand_a_name, m2m_folder in (
        ("en_to_vi", "candidate_a_frozen_en_to_vi.tar.gz", "mt_m2m100_418m__en_to_vi"),
        ("vi_to_en", "candidate_a_frozen_vi_to_en.tar.gz", "mt_m2m100_418m__vi_to_en"),
    ):
        cand_a_archive = base_dir / "mt_nllb_600m_a" / cand_a_name
        base_rep, base_rows, base_sha = load_archive_rows(cand_a_archive)
        base_safety = safety_summary(base_rows)
        challengers = []
        m2m_dir = base_dir / m2m_folder
        for tar_path in sorted(m2m_dir.glob("*.tar.gz")):
            stage_name = tar_path.name.replace(".tar.gz", "")
            ch_rep, ch_rows, ch_sha = load_archive_rows(tar_path)
            metrics = paired_comparison(base_rows, ch_rows, repeats=1000, seed=20260922)
            ch_safety = safety_summary(ch_rows)
            challengers.append(
                {
                    "stage": stage_name,
                    "model": ch_rep.get("model"),
                    "adapter": ch_rep.get("adapter"),
                    "archive_path": str(tar_path.relative_to(ROOT)).replace("\\", "/"),
                    "archive_sha256": ch_sha,
                    "metrics_vs_candidate_a": metrics,
                    "safety_failure_rate": ch_safety["failure_rate"],
                    "safety_failure_rate_delta_vs_candidate_a": round(
                        ch_safety["failure_rate"] - base_safety["failure_rate"], 6
                    ),
                }
            )
        directions_out[direction] = {
            "baseline_candidate_a": {
                "model": base_rep.get("model"),
                "adapter": base_rep.get("adapter"),
                "archive_path": str(cand_a_archive.relative_to(ROOT)).replace("\\", "/"),
                "archive_sha256": base_sha,
                "samples": len(base_rows),
                "sacrebleu": base_rep.get("sacrebleu"),
                "chrf2": base_rep.get("chrf2"),
                "safety_failure_rate": base_safety["failure_rate"],
            },
            "challengers": challengers,
        }

    out = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "manifest": "data/eval/mt_selection_dev.jsonl",
        "manifest_sha256": "a073b05299128ed3131c8eb674c17e1b44e9d25ae1166c6b59feba5622d49f6c",
        "bootstrap": {"repeats": 1000, "seed": 20260922, "paired_by": "id"},
        "directions": directions_out,
    }
    out_path = ROOT / "data" / "reports" / "general_domain" / "selection_dev_paired_comparison.json"
    write_durable_json(
        out_path,
        out,
        maximum_bytes=10_000_000,
        label="Selection-dev paired bootstrap comparison",
    )
    return out


def build_human_review_report() -> dict[str, Any]:
    preds_by_model: dict[str, dict[str, dict[str, Any]]] = {}
    for m_key, rel_path in MODEL_PREDICTION_PATHS.items():
        full_path = ROOT / rel_path
        with full_path.open("r", encoding="utf-8") as handle:
            preds_by_model[m_key] = {
                row["id"]: row for row in (json.loads(line) for line in handle if line.strip())
            }

    all_reviewed_ids = FLAGGED_SAMPLE_IDS + STRATIFIED_NON_FLAGGED_IDS
    per_model_counts: dict[str, Counter[str]] = {m: Counter() for m in MODEL_PREDICTION_PATHS}
    per_model_clean_count: Counter[str] = Counter()
    domain_distribution: Counter[str] = Counter()
    length_bucket_distribution: Counter[str] = Counter()
    reviewed_items: list[dict[str, Any]] = []

    for rid in all_reviewed_ids:
        base_row = preds_by_model["nllb_greedy"][rid]
        src = base_row["source"]
        ref = base_row["reference"]
        dom = classify_general_domain(src, ref)
        word_count = len(src.split())
        if word_count <= 6:
            len_bucket = "short_1_6_words"
        elif word_count <= 11:
            len_bucket = "medium_7_11_words"
        else:
            len_bucket = "long_12plus_words"

        domain_distribution[dom] += 1
        length_bucket_distribution[len_bucket] += 1

        ann = HUMAN_ANNOTATIONS[rid]
        model_outputs: dict[str, Any] = {}
        for m_key in MODEL_PREDICTION_PATHS:
            hyp = preds_by_model[m_key][rid]["hypothesis"]
            tags = ann["model_tags"].get(m_key, [])
            if not tags:
                per_model_clean_count[m_key] += 1
            for t in tags:
                per_model_counts[m_key][t] += 1
            model_outputs[m_key] = {
                "hypothesis": hyp,
                "error_tags": tags,
            }

        reviewed_items.append(
            {
                "id": rid,
                "review_group": ann["review_group"],
                "domain": dom,
                "length_bucket": len_bucket,
                "source_word_count": word_count,
                "source": src,
                "reference": ref,
                "human_note": ann["human_note"],
                "models": model_outputs,
            }
        )

    # Also audit the 10 E2E WAV translations from phase3_real_wav_e2e_benchmark.json
    e2e_audio_findings = [
        {
            "filename": "VE-0247.wav",
            "direction": "vi_to_en",
            "source_or_asr": "bao lâu thì có đồ uống.",
            "reference": "How long until the drinks are ready?",
            "e2e_mt_output": "I'll have a drink.",
            "error_tags": ["hallucination", "register_style"],
            "human_note": "NLLB int8 E2E pipeline turns question 'How long until drinks are ready?' into first-person statement 'I'll have a drink.' due to lowercase ASR transcript without question mark.",
        },
        {
            "filename": "VE-0588.wav",
            "direction": "vi_to_en",
            "source_or_asr": "anh cần thêm dây không.",
            "reference": "Do you need an extra cable?",
            "e2e_mt_output": "I need more wires.",
            "error_tags": ["hallucination", "register_style"],
            "human_note": "Pronoun flip ('Anh cần... không' -> 'I need...') caused by ASR punctuation period '.' instead of '?' on interrogative utterance.",
        },
        {
            "filename": "EV-0182.wav",
            "direction": "en_to_vi",
            "source_or_asr": "Well, at one point, yes, what? The store, drama four, not so wonderful.",
            "reference": None,
            "e2e_mt_output": "Có lúc, có gì, cửa hàng, kịch 4 không tuyệt vời.",
            "error_tags": ["hallucination", "register_style"],
            "human_note": "Spontaneous conversational English disfluencies cause ASR word-boundary confusion ('drama four'), cascading into literal incomprehensible Vietnamese.",
        },
        {
            "filename": "EV-0240.wav",
            "direction": "en_to_vi",
            "source_or_asr": "Remember, I've ordered a cake for tonight's birthday party. Let me know the status, please.",
            "reference": None,
            "e2e_mt_output": "Nhớ, tôi đã đặt bánh cho bữa tiệc sinh nhật tối nay.",
            "error_tags": ["omission"],
            "human_note": "CRITICAL MULTI-SENTENCE OMISSION: The second sentence ('Let me know the status, please.') is completely dropped during single-segment NLLB decoding.",
        },
        {
            "filename": "EV-0250.wav",
            "direction": "en_to_vi",
            "source_or_asr": "So we will send your payment to fossil gas. Is there anything else I can help you with today?",
            "reference": None,
            "e2e_mt_output": "Vậy chúng tôi sẽ gửi tiền của bạn cho khí hóa thạch.",
            "error_tags": ["omission", "proper_noun"],
            "human_note": "CRITICAL MULTI-SENTENCE OMISSION: The second sentence ('Is there anything else I can help you with today?') is completely dropped, and utility name 'Fossil Gas' is translated literally.",
        },
    ]

    summary_by_model = {}
    for m_key in MODEL_PREDICTION_PATHS:
        counts = {cat: per_model_counts[m_key].get(cat, 0) for cat in TAXONOMY_CATEGORIES}
        summary_by_model[m_key] = {
            "reviewed_samples": len(all_reviewed_ids),
            "error_free_samples": per_model_clean_count[m_key],
            "error_free_rate": round(per_model_clean_count[m_key] / len(all_reviewed_ids), 4),
            "total_error_tags": sum(counts.values()),
            "taxonomy_counts": counts,
        }

    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "review_provenance": {
            "status": "annotation_draft_pending_bilingual_human_signoff",
            "independent_human_review_complete": False,
            "reviewer_id": None,
            "reviewer_qualification": None,
            "reviewed_at": None,
            "signoff_artifact": None,
            "usage_constraint": "Do not present these labels as completed human review until reviewer identity, timestamp, and sign-off are recorded.",
        },
        "manifest": "data/phase3_sample/vi_to_en_samples_100.jsonl",
        "manifest_sha256": "893958a17da490ac2f97389e71c35340beac3f705979f5cedad230f83b35dde7",
        "coverage": {
            "total_manifest_rows": 100,
            "total_safety_flagged_rows_across_all_models": len(FLAGGED_SAMPLE_IDS),
            "reviewed_safety_flagged_rows": len(FLAGGED_SAMPLE_IDS),
            "safety_flagged_review_coverage_rate": 1.0,
            "total_non_flagged_rows": 96,
            "reviewed_non_flagged_rows": len(STRATIFIED_NON_FLAGGED_IDS),
            "non_flagged_review_coverage_rate": round(len(STRATIFIED_NON_FLAGGED_IDS) / 96.0, 4),
            "total_reviewed_rows": len(all_reviewed_ids),
            "domain_distribution": dict(domain_distribution),
            "length_bucket_distribution": dict(length_bucket_distribution),
            "e2e_source_audio_rows": 10,
            "e2e_rows_with_draft_findings": len(e2e_audio_findings),
            "e2e_per_file_review_complete": False,
        },
        "taxonomy_definitions": {
            "number_error": "Mistranslated, dropped, or altered cardinal/ordinal numbers.",
            "negation_error": "Flipped polarity or spurious negative tag questions ('không?' -> 'didn't I?').",
            "time_expression": "Point-in-time vs duration confusion ('ba giờ' -> 'three hours'), or tense distortion (future/imperative -> past tense).",
            "proper_noun": "Mistranslated named entities, brand names, or institutional terms.",
            "dosage_unit": "Omitted or corrupted measurement/clinical units ('viên' -> omitted, 'oát' -> 'oats').",
            "omission": "Dropped clauses, second sentences in multi-sentence turns, or key modifiers ('lại', 'thêm', 'chính').",
            "hallucination": "Semantically fabricated content or polysemy collision ('băng cố định' -> 'fixed ice', 'cầu thang bộ' -> 'escalator', 'hàng' -> 'row', 'thêm đường' -> 'sugarcoat it').",
            "register_style": "Unnatural literal calques, pronoun flips ('Anh' -> 'I'/'He'), or awkward phrasing.",
        },
        "summary_by_model": summary_by_model,
        "e2e_audio_draft_findings": e2e_audio_findings,
        "reviewed_rows": reviewed_items,
    }

    out_path = ROOT / "data" / "reports" / "general_domain" / "human_review_taxonomy.json"
    write_durable_json(
        out_path,
        report,
        maximum_bytes=10_000_000,
        label="Human review error taxonomy report",
    )
    return report


if __name__ == "__main__":
    sel_out = build_selection_dev_paired_comparison()
    hr_out = build_human_review_report()
    print(json.dumps({"coverage": hr_out["coverage"], "summary_by_model": hr_out["summary_by_model"]}, indent=2))
