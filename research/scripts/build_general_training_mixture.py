"""Build and audit a decontaminated, domain-balanced general+clinical MT training mixture."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import re
import sys
import unicodedata
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.durable_json import write_durable_json  # noqa: E402
from src.pipeline.stable_yaml import read_stable_yaml_mapping  # noqa: E402


TOKEN_RE = re.compile(r"\w+", flags=re.UNICODE)
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
WHITESPACE_RE = re.compile(r"\s+")

DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "medical": (
        "bác sĩ", "bệnh nhân", "thuốc", "viên", "liều", "khám", "triệu chứng",
        "đau", "dị ứng", "xét nghiệm", "huyết áp", "tiêm", "phẫu thuật", "nhập viện",
        "doctor", "patient", "medication", "tablet", "pill", "dose", "dosage",
        "symptom", "painkiller", "hospital", "clinic", "blood pressure", "allergy",
        "bandage", "băng cố định", "giảm đau",
    ),
    "travel": (
        "khách sạn", "phòng", "tàu", "xe đạp", "sân bay", "hộ chiếu", "chuyến bay",
        "hành lý", "nhà ga", "trạm", "thang máy", "cầu thang", "phố cổ", "đảo",
        "hotel", "room", "train", "flight", "airport", "passport", "luggage",
        "station", "bicycle", "tour", "island", "lobby", "check out", "checking out",
    ),
    "public_service": (
        "hóa đơn", "mã số thuế", "thẻ quốc tế", "rút tiền", "bảo hành", "kho",
        "giao hàng", "báo giá", "bản sao", "xác nhận", "hồ sơ", "quầy", "thất lạc",
        "invoice", "tax code", "warranty", "withdraw", "warehouse", "delivery",
        "quotation", "copy", "counter", "lost property", "shipment", "tracking",
    ),
    "technology": (
        "tai nghe", "âm thanh", "đường dẫn", "cuộc họp", "mạng", "gọi video",
        "bản đồ", "kỹ thuật", "lỗi", "oát", "pin", "máy cơ bản", "email", "nhập rồi",
        "headphones", "audio", "meeting link", "mobile data", "video call",
        "technical support", "error", "watts", "battery", "camera", "confirmation email",
    ),
    "education": (
        "trình bày", "hạn cuối", "sự kiện", "tiêu chí", "đánh giá", "diễn giả",
        "ví dụ", "tiến độ", "lĩnh vực", "hội thảo", "bài giảng",
        "presentation", "deadline", "event", "evaluation criteria", "speaker",
        "example", "schedule", "progress", "field", "networking",
    ),
    "daily_conversation": (
        "đồ uống", "bữa tối", "quán", "cà phê", "đường", "bắp rang", "áo", "cỡ",
        "giảm giá", "phần trăm", "cuối tuần", "rảnh", "chờ", "cảm ơn",
        "drink", "dinner", "coffee", "sugar", "popcorn", "shirt", "weekend",
        "wait", "thank you", "crowded",
    ),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_decontamination_text(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text or "")
    normalized = CONTROL_CHAR_RE.sub(" ", normalized).casefold()
    tokens = TOKEN_RE.findall(normalized)
    return " ".join(tokens)


def token_set(normalized_text: str) -> frozenset[str]:
    if not normalized_text:
        return frozenset()
    return frozenset(normalized_text.split())


def char_ngrams(normalized_text: str, n: int = 3) -> frozenset[str]:
    compact = normalized_text.replace(" ", "")
    if not compact:
        return frozenset()
    if len(compact) <= n:
        return frozenset({compact})
    return frozenset(compact[i : i + n] for i in range(len(compact) - n + 1))


def jaccard_similarity(left: frozenset[str], right: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    intersection = len(left & right)
    if intersection == 0:
        return 0.0
    union = len(left | right)
    return intersection / union if union else 0.0


def classify_general_domain(source_text: str, target_text: str, default_domain: str = "daily_conversation") -> str:
    combined = f"{source_text} {target_text}".casefold()
    best_domain = default_domain if default_domain != "general_multi" else "daily_conversation"
    best_score = 0
    for domain, keywords in DOMAIN_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in combined)
        if score > best_score:
            best_score = score
            best_domain = domain
    return best_domain


@dataclass(frozen=True)
class ProtectedEntry:
    manifest_name: str
    record_id: str
    raw_source: str
    raw_target: str
    norm_source: str
    norm_target: str
    source_tokens: frozenset[str]
    target_tokens: frozenset[str]
    source_ngrams: frozenset[str]
    target_ngrams: frozenset[str]


@dataclass(frozen=True)
class DecontaminationMatch:
    level: str
    manifest_name: str
    protected_id: str
    similarity: float
    reason: str


class DecontaminationIndex:
    """Four-level decontamination index against protected evaluation manifests."""

    def __init__(
        self,
        *,
        fuzzy_token_threshold: float = 0.80,
        fuzzy_ngram_threshold: float = 0.82,
        ngram_size: int = 3,
        max_fuzzy_entries_per_manifest: int = 1500,
    ) -> None:
        self.fuzzy_token_threshold = fuzzy_token_threshold
        self.fuzzy_ngram_threshold = fuzzy_ngram_threshold
        self.ngram_size = ngram_size
        self.max_fuzzy_entries_per_manifest = max_fuzzy_entries_per_manifest

        self.exact_ids: dict[str, tuple[str, str]] = {}
        self.exact_pairs: dict[tuple[str, str], tuple[str, str]] = {}
        self.exact_texts: dict[str, tuple[str, str]] = {}
        self.norm_pairs: dict[tuple[str, str], tuple[str, str]] = {}
        self.norm_texts: dict[str, tuple[str, str]] = {}

        self.fuzzy_entries: list[ProtectedEntry] = []
        self.token_inverted_index: dict[str, list[int]] = defaultdict(list)

    def add_protected_row(
        self,
        *,
        manifest_name: str,
        record_id: str,
        source_text: str,
        target_text: str,
        enable_fuzzy: bool = True,
    ) -> None:
        rid = record_id.strip()
        raw_src = source_text.strip()
        raw_tgt = target_text.strip()
        norm_src = normalize_decontamination_text(raw_src)
        norm_tgt = normalize_decontamination_text(raw_tgt)

        if rid and rid not in self.exact_ids:
            self.exact_ids[rid] = (manifest_name, rid)

        if raw_src and raw_tgt:
            self.exact_pairs.setdefault((raw_src, raw_tgt), (manifest_name, rid))
            self.exact_pairs.setdefault((raw_tgt, raw_src), (manifest_name, rid))
        if raw_src:
            self.exact_texts.setdefault(raw_src, (manifest_name, rid))
        if raw_tgt:
            self.exact_texts.setdefault(raw_tgt, (manifest_name, rid))

        if norm_src and norm_tgt:
            self.norm_pairs.setdefault((norm_src, norm_tgt), (manifest_name, rid))
            self.norm_pairs.setdefault((norm_tgt, norm_src), (manifest_name, rid))
        if norm_src:
            self.norm_texts.setdefault(norm_src, (manifest_name, rid))
        if norm_tgt:
            self.norm_texts.setdefault(norm_tgt, (manifest_name, rid))

        if enable_fuzzy and (norm_src or norm_tgt):
            src_toks = token_set(norm_src)
            tgt_toks = token_set(norm_tgt)
            entry = ProtectedEntry(
                manifest_name=manifest_name,
                record_id=rid,
                raw_source=raw_src,
                raw_target=raw_tgt,
                norm_source=norm_src,
                norm_target=norm_tgt,
                source_tokens=src_toks,
                target_tokens=tgt_toks,
                source_ngrams=char_ngrams(norm_src, self.ngram_size),
                target_ngrams=char_ngrams(norm_tgt, self.ngram_size),
            )
            idx = len(self.fuzzy_entries)
            self.fuzzy_entries.append(entry)
            for tok in src_toks | tgt_toks:
                if len(tok) >= 3:
                    self.token_inverted_index[tok].append(idx)

    def check_candidate(
        self,
        *,
        record_id: str,
        source_text: str,
        target_text: str,
    ) -> DecontaminationMatch | None:
        rid = (record_id or "").strip()
        if rid and rid in self.exact_ids:
            manifest_name, pid = self.exact_ids[rid]
            return DecontaminationMatch(
                level="exact_id",
                manifest_name=manifest_name,
                protected_id=pid,
                similarity=1.0,
                reason=f"Record ID {rid!r} matches protected ID in {manifest_name}",
            )

        raw_src = (source_text or "").strip()
        raw_tgt = (target_text or "").strip()
        if (raw_src, raw_tgt) in self.exact_pairs:
            manifest_name, pid = self.exact_pairs[(raw_src, raw_tgt)]
            return DecontaminationMatch(
                level="exact_pair",
                manifest_name=manifest_name,
                protected_id=pid,
                similarity=1.0,
                reason=f"Exact pair matches protected record {pid} in {manifest_name}",
            )
        if raw_src in self.exact_texts:
            manifest_name, pid = self.exact_texts[raw_src]
            return DecontaminationMatch(
                level="exact_pair",
                manifest_name=manifest_name,
                protected_id=pid,
                similarity=1.0,
                reason=f"Exact source text matches protected record {pid} in {manifest_name}",
            )
        if raw_tgt in self.exact_texts:
            manifest_name, pid = self.exact_texts[raw_tgt]
            return DecontaminationMatch(
                level="exact_pair",
                manifest_name=manifest_name,
                protected_id=pid,
                similarity=1.0,
                reason=f"Exact target text matches protected record {pid} in {manifest_name}",
            )

        norm_src = normalize_decontamination_text(raw_src)
        norm_tgt = normalize_decontamination_text(raw_tgt)
        if (norm_src, norm_tgt) in self.norm_pairs:
            manifest_name, pid = self.norm_pairs[(norm_src, norm_tgt)]
            return DecontaminationMatch(
                level="normalized_pair",
                manifest_name=manifest_name,
                protected_id=pid,
                similarity=1.0,
                reason=f"Normalized pair matches protected record {pid} in {manifest_name}",
            )
        if norm_src and norm_src in self.norm_texts:
            manifest_name, pid = self.norm_texts[norm_src]
            return DecontaminationMatch(
                level="normalized_pair",
                manifest_name=manifest_name,
                protected_id=pid,
                similarity=1.0,
                reason=f"Normalized source matches protected record {pid} in {manifest_name}",
            )
        if norm_tgt and norm_tgt in self.norm_texts:
            manifest_name, pid = self.norm_texts[norm_tgt]
            return DecontaminationMatch(
                level="normalized_pair",
                manifest_name=manifest_name,
                protected_id=pid,
                similarity=1.0,
                reason=f"Normalized target matches protected record {pid} in {manifest_name}",
            )

        src_toks = token_set(norm_src)
        tgt_toks = token_set(norm_tgt)
        candidate_indices: Counter[int] = Counter()
        for tok in src_toks | tgt_toks:
            if len(tok) >= 3 and tok in self.token_inverted_index:
                for idx in self.token_inverted_index[tok]:
                    candidate_indices[idx] += 1

        if not candidate_indices:
            return None

        src_ngrams: frozenset[str] | None = None
        tgt_ngrams: frozenset[str] | None = None

        for idx, shared_count in candidate_indices.most_common(25):
            if shared_count < 2:
                break
            entry = self.fuzzy_entries[idx]
            for cand_toks, prot_toks, cand_norm, side_label, prot_ngrams in (
                (src_toks, entry.source_tokens, norm_src, "source", entry.source_ngrams),
                (tgt_toks, entry.target_tokens, norm_tgt, "target", entry.target_ngrams),
                (src_toks, entry.target_tokens, norm_src, "cross_src_tgt", entry.target_ngrams),
                (tgt_toks, entry.source_tokens, norm_tgt, "cross_tgt_src", entry.source_ngrams),
            ):
                if not cand_toks or not prot_toks:
                    continue
                tok_sim = jaccard_similarity(cand_toks, prot_toks)
                if tok_sim >= self.fuzzy_token_threshold:
                    return DecontaminationMatch(
                        level="fuzzy_similarity",
                        manifest_name=entry.manifest_name,
                        protected_id=entry.record_id,
                        similarity=round(tok_sim, 4),
                        reason=f"Fuzzy token Jaccard {tok_sim:.3f} ({side_label}) with {entry.record_id} in {entry.manifest_name}",
                    )
                if tok_sim >= 0.55:
                    if side_label in ("source", "cross_src_tgt"):
                        if src_ngrams is None:
                            src_ngrams = char_ngrams(norm_src, self.ngram_size)
                        cand_ng = src_ngrams
                    else:
                        if tgt_ngrams is None:
                            tgt_ngrams = char_ngrams(norm_tgt, self.ngram_size)
                        cand_ng = tgt_ngrams
                    ng_sim = jaccard_similarity(cand_ng, prot_ngrams)
                    if ng_sim >= self.fuzzy_ngram_threshold:
                        return DecontaminationMatch(
                            level="fuzzy_similarity",
                            manifest_name=entry.manifest_name,
                            protected_id=entry.record_id,
                            similarity=round(ng_sim, 4),
                            reason=f"Fuzzy char-{self.ngram_size}gram Jaccard {ng_sim:.3f} ({side_label}) with {entry.record_id} in {entry.manifest_name}",
                        )
        return None


def extract_row_fields(row: dict[str, Any], schema: str = "standard") -> tuple[str, str, str]:
    record_id = str(row.get("id") or row.get("pair_id") or "")
    if schema == "phase3_vi_to_en" or ("vi" in row and "en_ref" in row):
        return record_id, str(row.get("vi") or ""), str(row.get("en_ref") or "")
    if schema == "phase3_en_to_vi" or ("en" in row and "vi_ref" in row):
        return record_id, str(row.get("en") or ""), str(row.get("vi_ref") or "")
    source = str(row.get("source_text") or row.get("source") or "")
    target = str(row.get("target_text") or row.get("reference") or row.get("target") or "")
    return record_id, source, target


def check_cleaning_rules(
    source_text: str,
    target_text: str,
    rules: dict[str, Any],
) -> str | None:
    src = unicodedata.normalize("NFC", source_text or "").strip()
    tgt = unicodedata.normalize("NFC", target_text or "").strip()
    min_chars = int(rules.get("min_chars", 4))
    max_chars = int(rules.get("max_chars", 2000))
    if len(src) < min_chars or len(tgt) < min_chars:
        return "too_short"
    if len(src) > max_chars or len(tgt) > max_chars:
        return "too_long"
    if rules.get("reject_identical_source_target", True) and normalize_decontamination_text(src) == normalize_decontamination_text(tgt):
        return "untranslated_identity"
    ratio = len(src) / max(len(tgt), 1)
    min_ratio = float(rules.get("min_length_ratio", 0.25))
    max_ratio = float(rules.get("max_length_ratio", 4.0))
    if ratio < min_ratio or ratio > max_ratio:
        return "length_ratio_outlier"
    return None


def build_and_audit_mixture(
    config_path: Path,
    *,
    max_train_rows_per_source: int = 25000,
    output_manifest_path: Path | None = None,
    output_report_path: Path,
    allow_preview_output: bool = False,
) -> dict[str, Any]:
    config_doc = read_stable_yaml_mapping(
        config_path,
        label="General training mixture config",
        maximum_bytes=1_000_000,
    )
    cfg = config_doc.mapping
    decontam_cfg = cfg.get("decontamination") or {}
    cleaning_cfg = cfg.get("cleaning_rules") or {}
    balance_cfg = cfg.get("domain_balance") or {}
    forbidden_sources = {str(item) for item in (cfg.get("forbidden_training_sources") or [])}

    index = DecontaminationIndex(
        fuzzy_token_threshold=float(decontam_cfg.get("fuzzy_token_jaccard_threshold", 0.80)),
        fuzzy_ngram_threshold=float(decontam_cfg.get("fuzzy_char_ngram_threshold", 0.82)),
        ngram_size=int(decontam_cfg.get("char_ngram_size", 3)),
    )

    protected_inventory: list[dict[str, Any]] = []
    for item in decontam_cfg.get("protected_manifests") or []:
        rel_path = str(item["path"])
        full_path = (ROOT / rel_path).resolve()
        if not full_path.is_file():
            raise FileNotFoundError(f"Protected manifest not found: {full_path}")
        manifest_name = str(item["name"])
        schema = str(item.get("schema", "standard"))
        role = str(item.get("role", "protected"))
        enable_fuzzy = role in {
            "public_development",
            "locked_selection_dev",
            "locked_clinical_safety",
            "locked_terminology_challenge",
        }
        row_count = 0
        with full_path.open("r", encoding="utf-8") as handle:
            for line_Idx, line in enumerate(handle):
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                rid, src, tgt = extract_row_fields(row, schema=schema)
                index.add_protected_row(
                    manifest_name=manifest_name,
                    record_id=rid,
                    source_text=src,
                    target_text=tgt,
                    enable_fuzzy=enable_fuzzy or (line_Idx < 1000),
                )
                row_count += 1
        protected_inventory.append(
            {
                "name": manifest_name,
                "path": rel_path,
                "role": role,
                "schema": schema,
                "rows": row_count,
                "sha256": sha256_file(full_path),
            }
        )

    rejection_counts: Counter[str] = Counter()
    rejection_by_manifest: Counter[str] = Counter()
    rejection_examples: list[dict[str, Any]] = []
    domain_counts_raw: Counter[str] = Counter()
    kept_by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    source_summaries: list[dict[str, Any]] = []

    for src_cfg in cfg.get("sources") or []:
        dataset_name = str(src_cfg.get("dataset", ""))
        rel_path = src_cfg.get("path")
        if dataset_name in forbidden_sources or (rel_path and str(rel_path) in forbidden_sources):
            raise ValueError(f"Forbidden evaluation/blind source cannot be used for training: {dataset_name} ({rel_path})")
        if not src_cfg.get("enabled", False) or not rel_path:
            source_summaries.append(
                {
                    "dataset": dataset_name,
                    "split": src_cfg.get("split"),
                    "license": src_cfg.get("license"),
                    "license_class": src_cfg.get("license_class"),
                    "url_or_version": src_cfg.get("url_or_version"),
                    "corpus_scope": src_cfg.get("corpus_scope", "unknown"),
                    "license_review_status": src_cfg.get("license_review_status", "pending"),
                    "enabled": False,
                    "status": "configured_pending_acquisition",
                }
            )
            continue

        full_path = (ROOT / str(rel_path)).resolve()
        if not full_path.is_file():
            raise FileNotFoundError(f"Configured training source not found: {full_path}")

        scanned = 0
        kept = 0
        scan_truncated = False
        src_rejections: Counter[str] = Counter()
        default_domain = str(src_cfg.get("default_domain", "daily_conversation"))
        with full_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                if max_train_rows_per_source > 0 and scanned >= max_train_rows_per_source:
                    scan_truncated = True
                    break
                scanned += 1
                row = json.loads(line)
                rid, src_text, tgt_text = extract_row_fields(row, schema="standard")

                clean_issue = check_cleaning_rules(src_text, tgt_text, cleaning_cfg)
                if clean_issue is not None:
                    reason_key = f"cleaning:{clean_issue}"
                    rejection_counts[reason_key] += 1
                    src_rejections[reason_key] += 1
                    continue

                match = index.check_candidate(
                    record_id=rid,
                    source_text=src_text,
                    target_text=tgt_text,
                )
                if match is not None:
                    rejection_counts[match.level] += 1
                    src_rejections[match.level] += 1
                    rejection_by_manifest[match.manifest_name] += 1
                    if len(rejection_examples) < 25:
                        rejection_examples.append(
                            {
                                "candidate_id": rid,
                                "dataset": dataset_name,
                                "level": match.level,
                                "protected_manifest": match.manifest_name,
                                "protected_id": match.protected_id,
                                "similarity": match.similarity,
                                "reason": match.reason,
                                "source_preview": src_text[:140],
                                "target_preview": tgt_text[:140],
                            }
                        )
                    continue

                domain = classify_general_domain(src_text, tgt_text, default_domain=default_domain)
                domain_counts_raw[domain] += 1
                kept += 1
                unified_row = {
                    "id": rid,
                    "dataset": dataset_name,
                    "split": str(src_cfg.get("split", "train")),
                    "license": str(src_cfg.get("license", "")),
                    "license_class": str(src_cfg.get("license_class", "")),
                    "url_or_version": str(src_cfg.get("url_or_version", "")),
                    "corpus_scope": str(src_cfg.get("corpus_scope", "unknown")),
                    "source_lang": str(row.get("source_lang") or src_cfg.get("source_language", "vi")),
                    "target_lang": str(row.get("target_lang") or src_cfg.get("target_language", "en")),
                    "direction": str(row.get("direction") or f"{row.get('source_lang', 'vi')}_to_{row.get('target_lang', 'en')}"),
                    "domain": domain,
                    "weight": float(src_cfg.get("weight", 1.0)),
                    "source_text": unicodedata.normalize("NFC", src_text).strip(),
                    "target_text": unicodedata.normalize("NFC", tgt_text).strip(),
                }
                kept_by_domain[domain].append(unified_row)

        source_summaries.append(
            {
                "dataset": dataset_name,
                "split": src_cfg.get("split"),
                "path": str(rel_path),
                "sha256": sha256_file(full_path),
                "license": src_cfg.get("license"),
                "license_class": src_cfg.get("license_class"),
                "url_or_version": src_cfg.get("url_or_version"),
                "corpus_scope": src_cfg.get("corpus_scope", "unknown"),
                "license_review_status": src_cfg.get("license_review_status", "pending"),
                "enabled": True,
                "rows_scanned": scanned,
                "scan_truncated": scan_truncated,
                "rows_kept_after_decontamination": kept,
                "rejections": dict(src_rejections),
            }
        )

    rng = random.Random(int(cfg.get("seed", 20260922)))
    max_domain_share = float(balance_cfg.get("max_single_domain_share", 0.35))
    total_non_medical = sum(len(rows) for dom, rows in kept_by_domain.items() if dom != "medical")
    balanced_rows: list[dict[str, Any]] = []
    domain_counts_balanced: Counter[str] = Counter()

    if total_non_medical > 0:
        max_medical_rows = max(
            int(round((max_domain_share / max(1.0 - max_domain_share, 0.05)) * total_non_medical)),
            100,
        )
    else:
        max_medical_rows = min(len(kept_by_domain.get("medical", [])), 2000)

    for dom, rows in sorted(kept_by_domain.items()):
        shuffled = list(rows)
        rng.shuffle(shuffled)
        if dom == "medical" and len(shuffled) > max_medical_rows:
            selected = shuffled[:max_medical_rows]
        else:
            selected = shuffled
        balanced_rows.extend(selected)
        domain_counts_balanced[dom] = len(selected)

    rng.shuffle(balanced_rows)

    enabled_sources = [item for item in source_summaries if item.get("enabled")]
    enabled_scopes = {str(item.get("corpus_scope", "unknown")) for item in enabled_sources}
    blocking_reasons: list[str] = []
    if not enabled_sources:
        blocking_reasons.append("no_enabled_training_source")
    if "general" not in enabled_scopes and "general_multi" not in enabled_scopes:
        blocking_reasons.append("no_enabled_general_domain_source")
    if "clinical" not in enabled_scopes and "medical" not in enabled_scopes:
        blocking_reasons.append("no_enabled_clinical_source")
    if any(item.get("license_review_status") != "verified" for item in enabled_sources):
        blocking_reasons.append("enabled_source_license_not_verified")
    if any(bool(item.get("scan_truncated")) for item in enabled_sources):
        blocking_reasons.append("partial_source_scan")

    training_eligible = not blocking_reasons
    output_manifest_info: dict[str, Any] | None = None
    if output_manifest_path is not None:
        if not training_eligible and not allow_preview_output:
            raise ValueError(
                "Refusing to publish a training manifest because the mixture is preview-only: "
                + ", ".join(blocking_reasons)
            )
        output_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        with output_manifest_path.open("w", encoding="utf-8", newline="\n") as handle:
            for row in balanced_rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        output_manifest_info = {
            "path": str(output_manifest_path.relative_to(ROOT)) if output_manifest_path.is_relative_to(ROOT) else str(output_manifest_path),
            "rows": len(balanced_rows),
            "sha256": sha256_file(output_manifest_path),
        }

    total_scanned = sum(int(s.get("rows_scanned", 0)) for s in source_summaries if s.get("enabled"))
    total_rejected = sum(rejection_counts.values())
    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "policy": cfg.get("policy"),
        "release_status": "training_eligible" if training_eligible else "preview_only",
        "training_eligibility": {
            "eligible": training_eligible,
            "blocking_reasons": blocking_reasons,
            "requirements": {
                "enabled_general_source": True,
                "enabled_clinical_source": True,
                "license_review_status": "verified",
                "full_source_scan": True,
            },
        },
        "config": {
            "path": str(config_path.relative_to(ROOT)) if config_path.is_relative_to(ROOT) else str(config_path),
            "sha256": config_doc.sha256,
        },
        "protected_manifests": protected_inventory,
        "decontamination_parameters": {
            "levels": [
                "exact_id",
                "exact_pair",
                "normalized_pair",
                "fuzzy_similarity",
            ],
            "fuzzy_token_jaccard_threshold": index.fuzzy_token_threshold,
            "fuzzy_char_ngram_threshold": index.fuzzy_ngram_threshold,
            "char_ngram_size": index.ngram_size,
            "fuzzy_entries_indexed": len(index.fuzzy_entries),
        },
        "sources": source_summaries,
        "summary": {
            "total_rows_scanned": total_scanned,
            "total_rows_rejected": total_rejected,
            "rejection_rate": round(total_rejected / max(total_scanned, 1), 6),
            "rejection_counts_by_level": dict(rejection_counts),
            "rejection_counts_by_protected_manifest": dict(rejection_by_manifest),
            "domain_classification_status": "keyword_inference_only_not_source_provenance",
            "domain_counts_before_cap": dict(domain_counts_raw),
            "domain_counts_after_cap": dict(domain_counts_balanced),
            "balancing_status": "medical_cap_only_target_weights_not_applied",
        },
        "rejection_examples": rejection_examples,
        "output_manifest": output_manifest_info,
    }
    output_report_path.parent.mkdir(parents=True, exist_ok=True)
    write_durable_json(
        output_report_path,
        report,
        maximum_bytes=20_000_000,
        label="Decontamination and mixture audit report",
    )
    return report


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=ROOT / "configs" / "general_training_mixture.yaml",
        help="Path to general training mixture YAML config.",
    )
    parser.add_argument(
        "--max-rows-per-source",
        type=int,
        default=25000,
        help="Maximum rows to scan per enabled source (0 for full file).",
    )
    parser.add_argument(
        "--output-manifest",
        type=Path,
        default=None,
        help="Optional output path for the decontaminated, domain-balanced JSONL manifest.",
    )
    parser.add_argument(
        "--output-report",
        type=Path,
        default=ROOT / "data" / "reports" / "general_domain" / "decontamination_and_mixture_audit.json",
        help="Output path for the JSON audit report.",
    )
    parser.add_argument(
        "--allow-preview-output",
        action="store_true",
        help="Allow writing an explicitly ineligible preview manifest (never use it for training/promotion).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    report = build_and_audit_mixture(
        args.config.resolve(),
        max_train_rows_per_source=args.max_rows_per_source,
        output_manifest_path=args.output_manifest.resolve() if args.output_manifest else None,
        output_report_path=args.output_report.resolve(),
        allow_preview_output=args.allow_preview_output,
    )
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
