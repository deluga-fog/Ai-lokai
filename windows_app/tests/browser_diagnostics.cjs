const assert = require('node:assert/strict');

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

module.exports = { attachBrowserDiagnostics };
