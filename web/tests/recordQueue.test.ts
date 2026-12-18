import assert from "node:assert/strict";
import { test } from "node:test";
import { filterRecordings, nextRecording, recordingQueue } from "../src/sign/recordQueue.ts";

const signs = ["A", "B", "Đau đầu", "Mặt trăng", "Mưa", "Cá sấu"].map((label, i) => ({
  label, vi: label, en: i === 3 ? "Moon" : "", cat: i < 2 ? "letter" : "word",
  forms: [], recording: i === 0 ? "001" : undefined,
}));
const queue = recordingQueue(signs, { B: 1, "Đau đầu": 2 }, new Set(["B"]));

test("queue keeps raw takes separate from reference videos", () => {
  assert.deepEqual(filterRecordings(queue, "published", "", "").map((r) => r.index), [0, 1]);
  assert.deepEqual(filterRecordings(queue, "pending", "", "").map((r) => r.index), [3, 4, 5]);
  assert.deepEqual(filterRecordings(queue, "recorded", "word", "dau").map((r) => r.index), [2]);
  assert.equal(filterRecordings(queue, "all", "word", "moon")[0].sign.label, "Mặt trăng");
});

test("next missing video wraps inside the chosen category without selecting current label", () => {
  assert.equal(nextRecording(queue, 3, "word")?.index, 4);
  assert.equal(nextRecording(queue, 5, "word")?.index, 3);
  assert.equal(nextRecording(queue, 0, "letter"), undefined);
  assert.equal(nextRecording(queue.slice(0, 4), 3, ""), undefined);
});
