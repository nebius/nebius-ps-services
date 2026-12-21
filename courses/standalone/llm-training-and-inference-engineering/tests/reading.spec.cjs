const { test, expect } = require('@playwright/test');
const fs = require('node:fs/promises');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

for (const width of [1440, 390, 320]) {
  test('offline reading at ' + width + ' pixels', async ({ browser, context, page }, info) => {
    const isolated = info.outputPath('standalone', 'index.html');
    await fs.mkdir(path.dirname(isolated), { recursive: true });
    await fs.copyFile(path.join(__dirname, '..', 'index.html'), isolated);
    const documentURL = pathToFileURL(isolated).href;
    const requests = [];
    page.on('request', request => {
      if (request.url() !== documentURL) requests.push(request.url());
    });
    await context.setOffline(true);
    await page.setViewportSize({ width, height: 900 });
    await page.goto(documentURL);
    await expect(page.locator('h1')).toHaveText('LLM Training and Inference Engineering');
    await expect(page.locator('.lesson')).toHaveCount(30);
    await expect(page.locator('.how-it-works figure svg')).toHaveCount(32);
    await expect(page.locator('nav a[href^="#lesson-"]')).toHaveCount(30);

    await page.keyboard.press('Tab');
    await expect(page.locator('.skip-link')).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.locator('main')).toBeFocused();
    await page.locator('nav > details > summary').focus();
    await page.keyboard.press('Space');
    await expect(page.locator('nav > details')).not.toHaveAttribute('open', '');
    await page.keyboard.press('Enter');
    await page.getByText('From prompt to generated text', { exact: true }).focus();
    await page.keyboard.press('Enter');
    await page.locator('nav a[href="#lesson-12"]').focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/#lesson-12$/);
    const answer = page.locator('#lesson-12 .practice-links details');
    await answer.locator('summary').focus();
    await page.keyboard.press('Enter');
    await expect(answer.locator('p')).toBeVisible();
    await page.keyboard.press('Space');
    await expect(answer.locator('p')).toBeHidden();

    const faults = await page.evaluate(() => {
      const findings = [];
      if (document.documentElement.scrollWidth > innerWidth + 1) findings.push('Page overflow');
      for (const link of document.querySelectorAll('a[href^="#"]')) {
        if (!document.getElementById(link.hash.slice(1))) findings.push(link.hash);
      }
      for (const svg of document.querySelectorAll('figure svg')) {
        let card;
        for (const item of svg.children) {
          if (item.tagName === 'rect') card = item.getBBox();
          if (item.tagName !== 'text') continue;
          const text = item.getBBox();
          if (!card || text.x < card.x || text.y < card.y ||
              text.x + text.width > card.x + card.width + 0.5 ||
              text.y + text.height > card.y + card.height + 0.5) {
            findings.push(svg.querySelector('title').textContent + ' / ' + item.textContent);
          }
        }
      }
      return findings;
    });
    expect(faults).toEqual([]);
    for (const [name, selector] of Object.entries({
      'lesson-12': '#lesson-12 figure',
      'lesson-19': '#lesson-19 figure',
      'memory-budget': 'figure:has(#memory-budget-t)',
      'workload-shapes': 'figure:has(#workload-shapes-t)',
    })) {
      await page.locator(selector).evaluate(element => {
        element.scrollIntoView({ block: 'center', behavior: 'instant' });
      });
      await page.screenshot({ path: info.outputPath(name + '.png') });
    }
    await page.evaluate(() => scrollTo({ top: 0, behavior: 'instant' }));
    await page.screenshot({ path: info.outputPath('opening.png') });
    if (width === 1440) {
      await page.evaluate(() => { document.documentElement.style.zoom = '2'; });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    }
    expect(requests).toEqual([]);
    console.log('Chrome', browser.version(), 'evidence', info.outputDir);
  });
}
