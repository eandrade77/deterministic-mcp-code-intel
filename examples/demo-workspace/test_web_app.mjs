import assert from 'node:assert/strict';
import test from 'node:test';
import { computeSavingsPct } from './web_app.mjs';

test('computes deterministic token reduction percentage', () => {
  assert.equal(computeSavingsPct(66154, 1090), 98.4);
});
