import test from 'node:test';
import assert from 'node:assert/strict';
import { near } from '../../healthdash/app/static/charts.js';

test('a habit with a number is shaded by how near it came to its goal', () => {
  const steps = { kind: 'auto', target: 8000 }, coffee = { kind: 'count', target: 2, at_most: 1 };
  assert.equal(near(steps, 5000, false), .625);
  assert.equal(near(steps, 0, false), null);
  assert.equal(near(steps, 9000, true), null);
  assert.equal(near(coffee, 4, false), .5);
  assert.equal(near({ kind: 'check', target: 1 }, .5, false), null);
});
