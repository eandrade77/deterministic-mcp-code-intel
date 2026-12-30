// Compact structured JSON reporter for `node --test` (Node 20/22+).
// Suppresses noisy console/TAP floods and emits one clean JSON line at completion.

export default async function* compactJsonReporter(source) {
  let passed = 0;
  let failed = 0;
  let skipped = 0;
  let todo = 0;
  const failures = [];

  for await (const event of source) {
    if (event.type === 'test:pass') {
      const d = event.data;
      if (d.details && d.details.type === 'suite') continue;
      if (d.skip) skipped += 1;
      else if (d.todo) todo += 1;
      else passed += 1;
    } else if (event.type === 'test:fail') {
      const d = event.data;
      const err = d.details && d.details.error ? d.details.error : null;
      const isSuiteContainer =
        d.details &&
        d.details.type === 'suite' &&
        err &&
        String(err.failureType || '') === 'subtestsFailed';
      if (isSuiteContainer) continue;

      failed += 1;
      if (failures.length < 25) {
        const rawMsg = err && err.message ? String(err.message) : 'Test failed';
        const rawStack = err && err.stack ? String(err.stack) : rawMsg;
        const cleanLines = rawStack
          .split(/\r?\n/)
          .filter(
            (ln) =>
              !ln.includes('node:internal/test_runner') &&
              !ln.includes('node:internal/process')
          )
          .slice(0, 10);

        failures.push({
          file: d.file || '',
          line: d.line || 1,
          test: d.name || '<unnamed>',
          message: rawMsg.split(/\r?\n/)[0].slice(0, 200),
          stack: cleanLines.join('\n'),
        });
      }
    }
  }

  const payload = {
    total: passed + failed + skipped + todo,
    passed,
    failed,
    skipped,
    todo,
    failures,
  };
  yield `\n__JS_INTEL_TEST_JSON__:${JSON.stringify(payload)}\n`;
}
