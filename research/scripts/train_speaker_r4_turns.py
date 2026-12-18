"""Reproduce the locked two PT turn estimators without contact with KD audio.

Run via .venv/Scripts/python.exe scripts/train_speaker_r4_turns.py from Onevoice.
Use numpy 2.5.3, scikit-learn 1.9.1. The result goes to tmp only.
"""
import os
import sys
from pathlib import Path
import hashlib
import json
from random import Random

for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
    os.environ[key] = "1"
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

sys.path.insert(0, str(Path.cwd()))
from scripts.benchmark_speaker_r4 import read_audio
from src.speaker_r4 import turns


def learn(x, target):
    clf = HistGradientBoostingClassifier(max_iter=105, max_leaf_nodes=23,
              l2_regularization=.3, max_bins=64, early_stopping=False, random_state=810)
    clf.fit(x, np.asarray(target))
    trees = [p[0].nodes for p in clf._predictors]
    packed = np.zeros((len(trees), max(map(len,trees)), 5))
    for i, tree in enumerate(trees):
        for j, field in enumerate(("feature_idx","num_threshold","left","right","value")):
            packed[i,:len(tree),j] = tree[field]
        leaves = np.flatnonzero(tree["is_leaf"])
        packed[i,:len(tree),4][tree["is_leaf"] == 0] = 0
        packed[i,leaves,2] = leaves
        packed[i,leaves,3] = leaves
    return packed, clf._baseline_prediction[0][0], max(t["depth"].max() for t in trees)


def main():
    src = Path("tmp/speaker-r4")
    items = {k: v for k, v in json.loads((src/"groundtruth.json").read_bytes())["items"].items()
             if v["split"] == "PT" and v["scenario_id"][0] in "ST"}
    keys = list(items)
    Random(7319).shuffle(keys)
    training = sorted(k for k in keys[:2656] if int(items[k]["team_id"][1:]) <= 32)
    assert len(training) == 2135
    pred = {r["file"]: r for r in map(json.loads, (src/"v1.jsonl").read_bytes().splitlines())
            if r["file"] in items}
    features, target = [], []
    for key in training:
        row = items[key]
        assert pred[key]["sha256"] == row["sha256"]
        x = read_audio(src/"wavs"/key,row["sha256"])
        t, f, secondary = turns._features(x, pred[key]["events"])
        features.append(f[~secondary])
        refs = [g["next_start_ms"] for g in row["turn_gaps_ms"]]
        target.extend(any(abs(u - a) <= 86 for a in refs) for u in t[~secondary])

    matrix = np.vstack(features)
    fields = {}
    for name, x in (("joint",matrix),("acoustic",matrix[:,3:])):
        fields[name], fields[name+"_bias"], fields[name+"_depth"] = learn(x, target)
    out = Path("tmp/r4-turns/reproduced.npz")
    out.parent.mkdir(parents=True,exist_ok=True)
    np.savez_compressed(out,**fields)
    print("SHA256",hashlib.sha256(out.read_bytes()).hexdigest())
    with np.load(turns.MODEL_PATH,allow_pickle=False) as baseline:
        for key,value in fields.items():
            np.testing.assert_array_equal(baseline[key],value)
    print("Numeric re-export matches the locked model")


if __name__ == "__main__":
    main()
