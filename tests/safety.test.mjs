import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { briefIssues, correctAsrDrugs, validateTranslation } from '../app/safetyGuard.ts';

test('correctAsrDrugs normalizes spoken Vietnamese and English drug names', () => {
  assert.equal(correctAsrDrugs('Uống pa ra xê ta môn 500 mg', 'vi'), 'Uống paracetamol 500 mg');
  assert.equal(correctAsrDrugs('Bác sĩ kê a mốc xi xi lin', 'vi'), 'Bác sĩ kê amoxicilin');
  assert.equal(correctAsrDrugs('Take para cetamol twice daily', 'en'), 'Take paracetamol twice daily');
  // Scientific protected term stays untouched.
  assert.equal(correctAsrDrugs('Tỷ lệ glucose bình thường', 'vi'), 'Tỷ lệ glucose bình thường');
});

test('validateTranslation catches missing numbers, units, negations, timing flips and drugs', () => {
  // Valid dose matching word numbers ("twice" <-> "2 lần").
  assert.equal(
    validateTranslation('Uống paracetamol 500 mg ngày 2 lần sau ăn.', 'Take paracetamol 500 mg twice a day after meals.', 'vi', 'en').passed,
    true,
  );
  // Missing dose number.
  const missNum = validateTranslation('Uống 2 viên mỗi sáng.', 'Take tablets every morning.', 'vi', 'en');
  assert.equal(missNum.passed, false);
  assert.ok(missNum.issues.some(i => i.kind === 'number'));

  // Missing negation.
  const missNeg = validateTranslation('Tôi không bị dị ứng thuốc.', 'I am allergic to medicine.', 'vi', 'en');
  assert.equal(missNeg.passed, false);
  assert.ok(missNeg.issues.some(i => i.kind === 'negation'));

  // Vietnamese final question particle does not falsely trigger negation.
  assert.equal(
    validateTranslation('Bạn có bị dị ứng thuốc không?', 'Do you have any drug allergies?', 'vi', 'en').passed,
    true,
  );

  // Timing inversion.
  const badTiming = validateTranslation('Uống thuốc trước ăn.', 'Take medicine after meals.', 'vi', 'en');
  assert.equal(badTiming.passed, false);
  assert.ok(badTiming.issues.some(i => i.kind === 'timing'));

  // Missing drug name.
  const missDrug = validateTranslation('Uống metformin 500 mg.', 'Take medicine 500 mg.', 'vi', 'en');
  assert.equal(missDrug.passed, false);
  assert.ok(missDrug.issues.some(i => i.kind === 'drug'));
});

test('mt/worker.js tracks matchedUrl explicitly instead of synthetic Response.url', () => {
  const src = readFileSync(new URL('../public/mt/worker.js', import.meta.url), 'utf8');
  assert.ok(src.includes('let matchedUrl = null;'));
  assert.ok(!src.includes('cached.url === cacheUrl'));
  assert.ok(!src.includes('cache.delete(cached.url)'));
});

test('English contractions count as negation, with a straight or a curly apostrophe', () => {
  for (const en of ["I couldn't eat.", 'She hasn\u2019t eaten.', "He isn't eating.", "We aren't eating.", 'I am unable to eat.', 'I cannot eat.']) {
    const result = validateTranslation('Tôi không ăn được.', en, 'vi', 'en');
    assert.equal(result.issues.some(i => i.kind === 'negation'), false, en);
  }
  // the sentence that showed a false "negation lost" warning on the public site
  assert.equal(
    validateTranslation('Tôi bị đau bụng từ hôm qua và không ăn được.', "I've had a stomachache since yesterday and couldn't eat.", 'vi', 'en').passed,
    true,
  );
  // a dropped negation is still caught
  assert.ok(validateTranslation('Tôi không ăn được.', 'I can eat.', 'vi', 'en').issues.some(i => i.kind === 'negation'));
  assert.ok(validateTranslation('I can eat.', 'Tôi không ăn được.', 'en', 'vi').issues.some(i => i.kind === 'negation'));
});

test('briefIssues gives a few words per kind of issue, once', () => {
  const result = validateTranslation('Uống 2 viên metformin trước ăn, không uống rượu.', 'Take metformin after meals and drink alcohol.', 'vi', 'en');
  assert.equal(result.passed, false);
  const vi = briefIssues(result.issues);
  assert.equal(new Set(vi).size, vi.length);
  assert.ok(vi.every(word => word.length <= 16), vi.join('|'));
  assert.ok(vi.includes('con số') && vi.includes('ý phủ định') && vi.includes('thời điểm uống'), vi.join('|'));
  assert.deepEqual(briefIssues(result.issues, true).length, vi.length);
  assert.deepEqual(briefIssues([]), []);
});
