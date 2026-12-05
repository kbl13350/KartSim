import test from 'node:test';
import assert from 'node:assert/strict';
import { createDiagnosticReport, auditSectionSurface, auditNativeRuntime } from './section-diagnostics.mjs';

test('preserve every affected section in grouped skip and candidate reports', () => {
  const report = createDiagnosticReport();
  const layout = { entries: [{}], exits: [{}], sampleBreak: { omitted: 5 } };
  for (const id of ['map:S001', 'map:S002']) auditSectionSurface(report, { id }, layout,
    { points: [], skipped: 'SURFACE_MAP_BUDGET', alternateIslands: 2 }, true);
  const issues = report.snapshot();
  assert.deepEqual(issues.find(i => i.code === 'SURFACE_MAP_BUDGET').sections, ['map:S001', 'map:S002']);
  assert.equal(issues.find(i => i.code === 'ALTERNATE_SURFACE_CANDIDATE').severity, 'warning');
  assert.equal(issues.find(i => i.code === 'REMOTE_SAMPLE_JUMP').severity, 'skip');
  assert.ok(!issues.some(i => i.code === 'SURFACE_EMPTY'));
  issues[0].sections.push('mutated');
  assert.ok(!report.snapshot()[0].sections.includes('mutated'));
});

test('native dynamics and unresolved issues remain visible without a success certification', () => {
  const report = createDiagnosticReport();
  auditNativeRuntime(report, { movingRoadTriangles: [{}], deferredRoadTriangles: [],
    roadIssues: [{ reason: 'unresolved material' }] });
  assert.ok(report.snapshot().some(i => i.code === 'DYNAMIC_ROAD_NOT_SIMULATED'));
  assert.ok(report.snapshot().some(i => i.message.includes('unresolved material')));
  assert.ok(report.snapshot().some(i => i.code === 'ESTIMATED_SURFACE_OWNERSHIP'));
});
