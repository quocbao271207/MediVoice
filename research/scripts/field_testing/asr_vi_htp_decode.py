"""Measure the RB3 Vietnamese ASR prototype against the app's sherpa-onnx recognizer.

Run next to asr_encoder_htp.py with QNN, sherpa_onnx, kaldi_native_fbank and
sentencepiece available. Only previously compiled HTP contexts are accepted.

  python asr_vi_htp_decode.py --model-dir gipformer-65m-rnnt-int8 \
    --wav-dir audio/vi_to_en --refs vi_to_en_samples_100.jsonl \
    --contexts encoder_f408.a8w8.htp_ctx.onnx encoder_f600.a8w8.htp_ctx.onnx \
    encoder_f1000.a8w8.htp_ctx.onnx --output btc.json

Use --cpu-control instead of --contexts to validate the Python search against
sherpa with the dynamic CPU encoder. Run the same benchmark separately on
vi_to_en_drugs.jsonl and its WAVs. Score either file in the submission venv:

  python asr_vi_htp_decode.py --score drugs.json --submission-dir PATH --output terms.json

Read actual waveforms, not eval_vi.npz: sherpa needs audio and the app applies
peak normalization before feature extraction. Neither path times disk I/O.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import wave
from collections import Counter, deque
from pathlib import Path

import numpy as np

if __package__:
    from . import asr_encoder_htp as encoder
else:
    import asr_encoder_htp as encoder

BEAM = 4
BONUS = 1.5
BLANK, UNKNOWN = 0, 2
START = (-1, BLANK)  # Zipformer decoder masks out negative padding.


class ContextGraph:
    """Token Aho-Corasick automaton with reversible partial phrase scores."""

    def __init__(self, phrases: list[list[int]]):
        self.edges = [{}]
        self.fail = [0]
        self.credit = [0.0]
        self.output = [0.0]
        for phrase in phrases:
            state = 0
            for token in phrase:
                if token not in self.edges[state]:
                    self.edges[state][token] = len(self.edges)
                    self.edges.append({})
                    self.fail.append(0)
                    self.credit.append(self.credit[state] + BONUS)
                    self.output.append(0.0)
                state = self.edges[state][token]
            self.output[state] = self.credit[state]

        queue = deque(self.edges[0].values())
        while queue:
            state = queue.popleft()
            for token, child in self.edges[state].items():
                suffix = self.transition(self.fail[state], token)
                self.fail[child] = suffix
                self.output[child] += self.output[suffix]
                queue.append(child)

        # A completed phrase earns its output score immediately. Keeping the
        # provisional prefix bonus as well would bias the next beam pruning
        # step twice, even if that credit were refunded at finalization.
        for state, score in enumerate(self.output):
            if score:
                self.credit[state] = 0.0

    def transition(self, state: int, token: int) -> int:
        while state and token not in self.edges[state]:
            state = self.fail[state]
        return self.edges[state].get(token, 0)

    def advance(self, state: int, token: int) -> tuple[int, float]:
        new = self.transition(state, token)
        return new, self.credit[new] - self.credit[state] + self.output[new]


def modified_beam_search(frames, logits, graph: ContextGraph) -> tuple[int, ...]:
    """One symbol per frame. Prune globally, bias the survivors, merge alignments."""
    hyps = {START: (0.0, 0)}
    for frame in frames:
        paths = list(hyps)
        scores = logits(frame, paths)
        scores -= scores.max(axis=1, keepdims=True)
        scores -= np.log(np.exp(scores).sum(axis=1, keepdims=True))
        scores += np.asarray([hyps[p][0] for p in paths], dtype=scores.dtype)[:, None]
        flat = scores.ravel()
        best = np.argpartition(flat, -BEAM)[-BEAM:]
        new = {}
        for index in best:
            row, token = divmod(int(index), scores.shape[1])
            path = paths[row]
            score, state = float(flat[index]), hyps[path][1]
            if token not in (BLANK, UNKNOWN):
                path += (token,)
                state, bias = graph.advance(state, token)
                score += bias
            if path in new:
                score = float(np.logaddexp(new[path][0], score))
            new[path] = (score, state)
        hyps = new

    # Settle any uncompleted hotword and length-normalize, including context.
    return max(hyps, key=lambda p: (hyps[p][0] - graph.credit[hyps[p][1]]) / len(p))[2:]


class BeamDecoder:
    def __init__(self, model: Path, hotwords: Path):
        import sentencepiece as spm

        self.dec = encoder.session(model / "decoder.onnx", False, 1, None)
        self.join = encoder.session(model / "joiner.int8.onnx", False, 1, None)
        self.bpe = spm.SentencePieceProcessor(model_file=str(model / "bpe.model"))
        for line in (model / "tokens.txt").read_text(encoding="utf-8").splitlines():
            piece, index = line.rsplit(" ", 1)
            if self.bpe.id_to_piece(int(index)) != piece:
                raise ValueError(f"BPE/token mismatch at {index}")
        phrases = [s.strip() for s in hotwords.read_text(encoding="utf-8").splitlines() if s.strip()]
        self.graph = ContextGraph(self.bpe.encode(phrases, out_type=int, num_threads=1))
        self.hotword_count = len(phrases)

    def __call__(self, frames: np.ndarray) -> str:
        cache = {}

        def logits(frame, paths):
            contexts = [p[-2:] for p in paths]
            unseen = list(dict.fromkeys(c for c in contexts if c not in cache))
            if unseen:
                dec = self.dec.run(None, {"y": np.asarray(unseen, dtype=np.int64)})[0]
                cache.update(zip(unseen, dec))
            feeds = {"encoder_out": np.repeat(frame[None], len(paths), axis=0),
                     "decoder_out": np.asarray([cache[c] for c in contexts])}
            return self.join.run(None, feeds)[0]

        tokens = modified_beam_search(frames, logits, self.graph)
        return self.bpe.decode(list(tokens)).strip().lower()


def sherpa_cpu(model: Path, hotwords: Path, threads: int):
    import sherpa_onnx

    rec = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(model / "encoder.int8.onnx"), decoder=str(model / "decoder.onnx"),
        joiner=str(model / "joiner.int8.onnx"), tokens=str(model / "tokens.txt"),
        model_type="transducer", num_threads=threads, decoding_method="modified_beam_search",
        max_active_paths=BEAM, modeling_unit="bpe", bpe_vocab=str(model / "bpe.vocab"),
        hotwords_file=str(hotwords), hotwords_score=BONUS,
    )

    def transcribe(samples):
        stream = rec.create_stream()
        stream.accept_waveform(16000, samples)
        rec.decode_stream(stream)
        return stream.result.text.strip().lower()

    return transcribe


def parse_contexts(paths: list[Path]) -> dict[int, Path]:
    contexts = {}
    for path in paths:
        match = re.fullmatch(r"encoder_f(408|600|1000)\..+\.htp_ctx\.onnx", path.name)
        if not match or int(match[1]) in contexts:
            raise ValueError(f"Expected one cached model per window, got {path}")
        contexts[int(match[1])] = path
    return dict(sorted(contexts.items()))


def bucket(n: int, windows) -> int | None:
    return min((w for w in windows if n <= w), default=None)


class Candidate:
    def __init__(self, args, hotwords, cpu):
        self.cpu = cpu
        self.decode = BeamDecoder(args.model_dir, hotwords)
        self.sessions = {}
        self.open_s = {}
        self.control = args.cpu_control
        if self.control:
            self.dynamic = encoder.session(args.model_dir / "encoder.int8.onnx", False, args.threads, None)
        else:
            for width, path in parse_contexts(args.contexts).items():
                start = time.perf_counter()
                session = encoder.session(path, True, 1, args.qnn_backend)
                if not any("QNN" in name.upper() for name in session.get_providers()):
                    raise RuntimeError(f"No QNN provider for {path}")
                shape = next(i.shape for i in session.get_inputs() if i.name == "x")
                if shape != [1, width, 80]:
                    raise ValueError(f"Unexpected shape {shape} in {path}")
                self.sessions[width] = session
                self.open_s[str(path)] = time.perf_counter() - start

    def __call__(self, samples):
        feat = encoder.fbank(samples)
        if self.control:
            session, route = self.dynamic, "cpu_control"
            x, lengths = feat[None], np.array([len(feat)], dtype=np.int64)
        else:
            width = bucket(len(feat), self.sessions)
            if width is None:
                return self.cpu(samples), "sherpa_fallback", len(feat), None
            session, route = self.sessions[width], f"htp_f{width}"
            x, lengths = encoder.fixed(feat, width)
        start = time.perf_counter()
        encoded, n = session.run(None, {"x": x, "x_lens": lengths})
        enc_ms = (time.perf_counter() - start) * 1000
        return self.decode(encoded[0, :int(n[0])]), route, len(feat), enc_ms


def samples_for(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wav:
        if wav.getparams()[:3] != (1, 2, 16000) or not wav.getnframes():
            raise ValueError(f"Expected mono PCM16 at 16 kHz: {path}")
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768


def normalize_gain(samples):
    # Match src/pipeline/asr/base.py in the submission, without importing the app.
    peak = float(np.max(np.abs(samples)))
    return samples if peak < 1e-4 else samples * (0.9 / peak)


def words(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", unicodedata.normalize("NFC", text).lower()).split()


def edits(ref, hyp) -> int:
    prev = list(range(len(hyp) + 1))
    for i, a in enumerate(ref, 1):
        cur = [i]
        for j, b in enumerate(hyp, 1):
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (a != b)))
        prev = cur
    return prev[-1]


def summarize(rows) -> dict:
    total = sum(len(words(r["ref"])) for r in rows)
    stats = {"clips": len(rows), "reference_words": total,
             "same_transcript": sum(r["cpu"] == r["candidate"] for r in rows),
             "routes": dict(Counter(r["route"] for r in rows))}
    for key in ("cpu", "candidate"):
        errors = sum(edits(words(r["ref"]), words(r[key])) for r in rows)
        p50, p95 = np.percentile([r[key + "_ms"] for r in rows], [50, 95])
        stats[key] = {"errors": errors, "wer": errors / total, "p50_ms": float(p50), "p95_ms": float(p95)}
    stats["p50_saved_ms"] = stats["cpu"]["p50_ms"] - stats["candidate"]["p50_ms"]
    return stats


def available_kib():
    path = Path("/proc/meminfo")
    if not path.exists():
        return None
    return next(int(line.split()[1]) for line in path.read_text().splitlines() if line.startswith("MemAvailable:"))


def benchmark(args):
    rows = []
    for line in args.refs.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            name = item.get("audio_filename") or item["id"] + ".wav"
            if Path(name).name != name or not name.endswith(".wav"):
                raise ValueError(f"Invalid WAV name {name!r}")
            rows.append({"clip": name, "ref": item["vi"]})
    if not rows or len({r["clip"] for r in rows}) != len(rows):
        raise ValueError("Need nonempty, unique WAV references")
    hotwords = args.hotwords or args.model_dir / "hotwords_asr_hotwords_vi_x.txt"
    first = normalize_gain(samples_for(args.wav_dir / rows[0]["clip"]))
    mem = {"before_cpu": available_kib()}
    start = time.perf_counter()
    cpu = sherpa_cpu(args.model_dir, hotwords, args.threads)
    cpu_open_s = time.perf_counter() - start
    cpu(first)
    for row in rows:
        samples = samples_for(args.wav_dir / row["clip"])
        start = time.perf_counter()
        row["cpu"] = cpu(normalize_gain(samples))
        row["cpu_ms"] = (time.perf_counter() - start) * 1000
    print(f"Sherpa finished {len(rows)} clips", flush=True)
    mem["after_cpu"] = available_kib()
    start = time.perf_counter()
    candidate = Candidate(args, hotwords, cpu)
    candidate_open_s = time.perf_counter() - start
    mem["after_open"] = available_kib()
    candidate(first)
    for row in rows:
        samples = samples_for(args.wav_dir / row["clip"])
        start = time.perf_counter()
        text, route, frames, enc_ms = candidate(normalize_gain(samples))
        elapsed = (time.perf_counter() - start) * 1000
        row.update(candidate=text, candidate_ms=elapsed, route=route, frames=frames, encoder_ms=enc_ms)
    mem["after_candidate"] = available_kib()
    delta = None if mem["after_cpu"] is None else (mem["after_cpu"] - mem["after_candidate"]) * 1024
    return {
        "mode": "cpu_control" if args.cpu_control else "htp", "refs": str(args.refs),
        "model_dir": str(args.model_dir), "threads": args.threads, "beam": BEAM,
        "hotwords": str(hotwords), "hotword_count": candidate.decode.hotword_count, "hotwords_score": BONUS,
        "cpu_open_s": cpu_open_s, "candidate_open_s": candidate_open_s, "context_open_s": candidate.open_s,
        "mem_available_kib": mem, "extra_bytes": delta, "summary": summarize(rows), "rows": rows,
    }


def score_terms(path: Path, submission_dir: Path) -> dict:
    sys.path.insert(0, str(submission_dir.resolve() / "scripts"))
    import eval_drug_terms as scorer

    lex = scorer.load_lexicon()
    rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    for r in rows:
        r["drugs"], _ = scorer.expected_terms(lex, r["ref"], "vi")
        for key in ("cpu", "candidate"):
            r[key + "_fix"], _ = scorer.correct_asr_terms(r[key], "vi")
    result = {"source": str(path), "clips": len(rows)}
    for key in ("cpu", "candidate", "cpu_fix", "candidate_fix"):
        hit, total = scorer.term_score(lex, rows, key, ["vi", "en"])
        result[key] = {"hit": hit, "total": total, "accuracy": hit / total if total else None}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--contexts", type=Path, nargs="+")
    mode.add_argument("--cpu-control", action="store_true")
    mode.add_argument("--score", type=Path)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--wav-dir", type=Path)
    parser.add_argument("--refs", type=Path)
    parser.add_argument("--hotwords", type=Path)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--qnn-backend")
    parser.add_argument("--submission-dir", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.score:
        if not args.submission_dir:
            parser.error("--score needs --submission-dir")
        report = score_terms(args.score, args.submission_dir)
    else:
        if not all((args.model_dir, args.wav_dir, args.refs)):
            parser.error("benchmark needs --model-dir, --wav-dir and --refs")
        report = benchmark(args)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
