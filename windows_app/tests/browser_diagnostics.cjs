const assert = require('node:assert/strict');

// Playwright's waitForFunction evals a serialized predicate in the page and is
// blocked by the Desktop's intentional script-src 'self' CSP. Poll the same
// predicate through evaluate instead; the test does not weaken production CSP.
async function waitForCspCompatibleFunction(page, predicate, arg, options = {}) {
  const timeout = Number.isFinite(options?.timeout) ? Math.max(0, options.timeout) : 30000;
  const deadline = Date.now() + timeout;
  let contextError = null;
  while (Date.now() <= deadline) {
    if (page.isClosed()) throw new Error('Cannot wait for a page condition after the page has closed.');
    try {
      if (await page.evaluate(predicate, arg)) return;
    } catch (error) {
      if (!/Execution context was destroyed|Cannot find context/i.test(error.message)) throw error;
      contextError = error;
    }
    const remaining = deadline - Date.now();
    if (remaining <= 0) break;
    await page.waitForTimeout(Math.min(50, remaining));
  }
  const reason = contextError ? `; last page context error: ${contextError.message}` : '';
  throw new Error(`Timed out after ${timeout}ms waiting for a CSP-compatible page condition${reason}`);
}

function attachBrowserDiagnostics(page, label = 'browser', options = {}) {
  const errors = [];
  const consoleErrors = [];
  let closeRequested = false;
  const record = (kind, detail) => {
    const error = `${kind}: ${detail}`;
    errors.push(error);
    console.error(`[${label}] ${error}`);
    // Closing the page aborts pending Playwright locators immediately. The real
    // browser error is logged above, rather than being hidden by a later timeout.
    if (!closeRequested && !page.isClosed()) {
      closeRequested = true;
      page.close().catch(closeError => {
        console.error(`[${label}] unable to close page after browser error: ${closeError.message}`);
      });
    }
  };

  page.on('pageerror', error => record('pageerror', error.stack || error.message));
  page.on('console', message => {
    if (message.type() !== 'error') return;
    const detail = message.text();
    consoleErrors.push(detail);
    if (options.isExpectedConsoleError?.(detail, message)) {
      console.warn(`[${label}] expected console.error: ${detail}`);
      return;
    }
    record('console.error', detail);
  });

  return {
    errors,
    consoleErrors,
    assertClean(stage) {
      assert.deepEqual(errors, [], `${stage}: ${errors.join('; ')}`);
    },
  };
}

module.exports = { attachBrowserDiagnostics, waitForCspCompatibleFunction };
