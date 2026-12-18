import assert from "node:assert/strict";
import { test } from "node:test";
import { baseline, constrain, freeRanges, hop, inside, limits, wantsDrag } from "../src/mascot/motion.ts";

test("the full sprite stays visible at the viewport edges, including its shadow and the RB3 tab boundary", () => {
  for (const [width, height, size] of [[424, 753 - 70, 50], [853, 480, 48], [1280, 720, 72], [1536, 864, 84]]) {
    const view = { left: 8, top: 7, right: width - 2, bottom: height - 2 };
    const bounds = limits(view, size);
    const top = constrain(-2000, -160, bounds);
    const bottom = constrain(8000, 8000, bounds);
    assert.ok(top.x >= view.left && top.y - baseline(size) >= view.top);
    assert.ok(bottom.x + size <= view.right && bottom.y - baseline(size) + size <= view.bottom);
    for (const [a, b] of [[top, bottom], [bottom, top], [top, { x: bottom.x, y: top.y }]]) {
      for (let i = 0; i <= 100; i++) {
        const { x, y } = hop(a, b, i / 100, bounds);
        assert.ok(inside(x, y, bounds), String(i));
      }
      assert.deepEqual(hop(a, b, 0, bounds), a);
      assert.ok(Math.abs(hop(a, b, 1, bounds).y - b.y) < 0.001);
    }
    assert.equal(inside(bottom.x, height + 5, bounds), false);
  }
});

test("landing ranges exclude controls, narrow obstacles, and a fully occupied fallback corner", () => {
  const obstacles = [
    { left: 180, top: 307, right: 354, bottom: 367 },
    { left: 74, top: 310, right: 76, bottom: 318 },
    { left: 4, top: 80, right: 400, bottom: 98 },
  ];
  assert.deepEqual(freeRanges(4, 340, 350, 50, obstacles), [[4, 22], [78, 128]]);
  assert.deepEqual(freeRanges(5, 340, 110, 50, obstacles), []);
  assert.deepEqual(freeRanges(100, 100, 350, 50, obstacles), [[100, 100]]);
  assert.deepEqual(freeRanges(250, 250, 350, 50, obstacles), []);
  assert.deepEqual(freeRanges(200, 150, 350, 50, []), []);
});

test("a slightly shaky tap does not drag the mascot", () => {
  assert.equal(wantsDrag(6, 4, "touch"), false);
  assert.equal(wantsDrag(0, 11.99, "touch"), false);
  assert.equal(wantsDrag(0, 12, "touch"), true);
  assert.equal(wantsDrag(4, 4, "mouse"), false);
  assert.equal(wantsDrag(6, 0, "mouse"), true);
});
