// Preserve the final page before each test's finally block closes the browser.
const { chromium } = require("playwright");
const path = require("node:path");
const launch = chromium.launch.bind(chromium);
chromium.launch = async (...args) => {
  const browser = await launch(...args);
  const close = browser.close.bind(browser);
  browser.close = async (...closeArgs) => {
    let number = 0;
    for (const context of browser.contexts()) {
      for (const page of context.pages()) {
        try {
          await page.screenshot({
            path: path.join(process.env.CHROMA_BROWSER_ARTIFACTS,
              `${process.env.CHROMA_BROWSER_CASE}-${++number}.png`),
            fullPage: true, timeout: 5000,
          });
        } catch (error) { console.error(`Could not save browser screenshot: ${error.message}`); }
      }
    }
    return close(...closeArgs);
  };
  return browser;
};
