const { test, expect } = require('@playwright/test');
const fs = require('node:fs/promises');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const metadata = require('../reference/course.json');

async function followReadingLinks(page) {
  // Open every subject so a keyboard user can reach each numbered lesson.
  for (const group of await page.locator('nav .subject').all()) {
    if (await group.getAttribute('open') === null) await group.locator('summary').press('Enter');
  }
  for (const link of await page.locator('nav a, main a[href^="#"]').all()) {
    await link.press('Enter');
    const landing = await link.evaluate(anchor => {
      const heading = document.querySelector(':target > :is(h2, h3)');
      const box = heading?.getBoundingClientRect();
      return {
        expected: anchor.hash,
        actual: location.hash,
        visible: !!box && box.height > 0 && box.top >= 0 && box.bottom <= innerHeight,
      };
    });
    expect(landing.actual).toBe(landing.expected);
    expect(landing.visible, landing.expected).toBe(true);
  }
}

for (const width of [1440, 390, 320]) {
  test('offline reading at ' + width + ' pixels', async ({ browser, context, page }, info) => {
    const isolated = info.outputPath('standalone', 'renamed-course.html');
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
    await expect(page.locator('html')).toHaveCSS('scroll-behavior', 'auto');
    const title = 'An Intuitive Guide to LLM Training and Inference';
    await expect(page).toHaveTitle(title);
    const heading = page.getByRole('heading', { level: 1 });
    await expect(heading).toHaveText(title);
    const opening = page.locator('header + .course-introduction, #orientation > h2');
    await expect(opening).toHaveText([/\S/, 'Start here']);
    await expect(opening.first()).toBeVisible();
    await page.screenshot({ path: info.outputPath('opening.png') });
    if (width === 1440) {
      const singleLine = await heading.evaluate(element => {
        const text = document.createRange();
        text.selectNodeContents(element);
        return text.getClientRects().length === 1;
      });
      expect(singleLine).toBe(true);
    }
    await expect(page.locator('.lesson')).toHaveCount(30);
    await expect(page.locator('.lesson-outcome > p:has(strong)')).toHaveCount(30);
    const method = page.locator('#lesson-17 .lesson-outcome')
      .getByText('speculative decoding', { exact: true });
    await expect(method).toHaveCSS('font-weight', '700');
    await expect(page.locator('.topic > figure > svg')).toHaveCount(metadata.diagrams.length);
    const figures = await page.locator('.topic > figure').evaluateAll(items => items.map(figure => ({
      lesson: figure.closest('.lesson').id,
      topic: figure.closest('.topic').querySelector('h3').textContent,
      caption: figure.querySelector('figcaption').textContent,
    })));
    expect(figures).toEqual(metadata.diagrams.map(({ lesson, topic, caption }) => ({ lesson, topic, caption })));
    const lessonLinks = page.locator('nav a[href^="#lesson-"]');
    await expect(lessonLinks).toHaveText(metadata.lessons.map(lesson => lesson.title));
    await expect(page.locator('.lesson > h2')).toHaveText(
      metadata.lessons.map((lesson, index) => (index + 1) + '. ' + lesson.title),
    );
    await expect(page.locator('nav details.subject > summary')).toHaveText(
      metadata.subjects.map(group => group.title),
    );
    const groups = await page.locator('nav details.subject > ol').evaluateAll(
      lists => lists.map(list => [list.start, list.children.length]),
    );
    expect(groups).toEqual(metadata.subjects.map(({ first }, index) => {
      const next = metadata.subjects[index + 1]?.first ?? metadata.lessons.length + 1;
      return [first, next - first];
    }));
    expect(await lessonLinks.evaluateAll(links => links.map(link => link.hash)))
      .toEqual(metadata.lessons.map(lesson => '#' + lesson.id));

    await page.keyboard.press('Tab');
    await expect(page.locator('.skip-link')).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.locator('main')).toBeFocused();
    await page.locator('nav > details > summary').focus();
    await page.keyboard.press('Space');
    await expect(page.locator('nav > details')).not.toHaveAttribute('open', '');
    await page.keyboard.press('Enter');
    await page.getByText('Token generation and caching', { exact: true }).focus();
    await page.keyboard.press('Enter');
    await page.locator('nav a[href="#lesson-12"]').focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/#lesson-12$/);
    const topic = '#lesson-12-keys-and-values-in-the-kv-cache';
    await page.locator('.topic-links a[href="' + topic + '"]').focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(documentURL + topic);
    const answer = page.locator(topic + ' .quiz details');
    await answer.locator('summary').focus();
    await page.keyboard.press('Enter');
    await expect(answer.locator('p')).toBeVisible();
    await page.keyboard.press('Space');
    await expect(answer.locator('p')).toBeHidden();
    await followReadingLinks(page);

    const faults = await page.evaluate(() => {
      const findings = [];
      const contents = [...document.querySelectorAll('nav a')];
      const sections = document.querySelectorAll('main > section');
      if (contents.length !== sections.length) findings.push('Incomplete contents');
      sections.forEach((section, index) => {
        const title = section.querySelector(':scope > h2').textContent.replace(/^\d+\. /, '');
        if (contents[index]?.hash !== '#' + section.id || contents[index].textContent !== title)
          findings.push('Contents mismatch ' + section.id);
      });
      if (document.documentElement.scrollWidth > innerWidth + 1) findings.push('Page overflow');
      for (const link of document.querySelectorAll('a[href^="#"]')) {
        if (!document.getElementById(link.hash.slice(1))) findings.push(link.hash);
      }
      for (const lesson of document.querySelectorAll('.lesson')) {
        const topics = lesson.querySelectorAll(':scope > .topic');
        const links = lesson.querySelectorAll(':scope > .lesson-outcome > .topic-links a');
        if (!topics.length || topics.length !== links.length) findings.push(lesson.id);
        topics.forEach((topic, index) => {
          const link = links[index];
          const heading = topic.querySelector(':scope > h3');
          if (!heading || link?.hash !== '#' + topic.id || link.textContent !== heading.textContent)
            findings.push('Topic navigation ' + topic.id);
          const quiz = topic.querySelector(':scope > .quiz');
          const tips = topic.querySelector(':scope > .tips');
          const question = quiz?.querySelector(':scope > p');
          const disclosure = quiz?.querySelector('details');
          const summary = disclosure?.querySelector('summary');
          const reply = disclosure?.querySelector('p');
          if (quiz?.querySelector('h4')?.textContent !== 'Quiz' || quiz.nextElementSibling !== tips ||
              !question?.textContent.trim() || !question.checkVisibility() ||
              tips?.querySelector('h4')?.textContent !== 'Tips' || !tips.querySelector('p')?.textContent.trim() ||
              !summary || !reply?.textContent.trim() || disclosure.open || reply.checkVisibility()) {
            findings.push('Missing or misplaced feedback ' + topic.id);
            return;
          }
          summary.click();
          if (!disclosure.open || !reply.checkVisibility()) findings.push('Cannot reveal ' + topic.id);
          summary.click();
          if (disclosure.open || reply.checkVisibility()) findings.push('Cannot hide ' + topic.id);
        });
      }
      for (const svg of document.querySelectorAll('figure svg')) {
        let card;
        const labels = [];
        for (const item of svg.children) {
          if (item.tagName === 'rect') card = item.getBBox();
          if (item.tagName !== 'text') continue;
          const text = item.getBBox();
          if (labels.some(b => text.x < b.x + b.width && b.x < text.x + text.width &&
              text.y < b.y + b.height && b.y < text.y + text.height))
            findings.push('Overlapping labels in ' + svg.querySelector('title').textContent);
          labels.push(text);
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
      'lesson-02': '#lesson-02 figure',
      'lesson-12': '#figure-lesson-12',
      'query-and-cache': '#figure-query-and-cache',
      'model-types': '#lesson-01 .lesson-outcome',
      'quiz': '#lesson-01-types-of-models .quiz',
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
    if (width === 1440) {
      await page.evaluate(() => { document.documentElement.style.zoom = '2'; });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    }
    expect(requests).toEqual([]);
    console.log('Chrome', browser.version(), 'evidence', info.outputDir);
  });
}
