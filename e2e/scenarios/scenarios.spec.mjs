/* Длинные пользовательские пути разделов (бывшие сценарии jsdom, tools/*_scenario.mjs): каждая
   проверка сценария — отдельная строка отчёта; тест падает, если провалена хоть одна. */
import { expect, test } from '../fixtures.mjs';
import { login, DEMO_PASSWORD, ADMIN_PASSWORD, factorCode } from '../helpers.mjs';
import { fundScenario } from './fund.mjs';
import { layersScenario } from './layers.mjs';
import { normsScenario } from './norms.mjs';
import { staysScenario } from './stays.mjs';
import { settingsScenario } from './settings.mjs';

/** Запуск функции-сценария в странице; возвращает строки с провалами. */
async function run(page, scenario, opts) {
  const lines = [];
  page.on('console', m => lines.push(m.text()));
  await page.exposeFunction('scenarioCode', username => factorCode(username, page));
  const result = await page.evaluate(scenario, opts);
  const failed = lines.filter(l => l.includes('❌'));
  expect(failed, `проверок пройдено ${result.passed}`).toEqual([]);
  expect(result.failed).toBe(0);
  expect(result.passed).toBeGreaterThan(0);
  test.info().annotations.push({ type: 'проверок', description: String(result.passed) });
}

test('«Настройки»: правила, мастер, проверитель, версия, поиск', async ({ page }) => {
  await login(page, 'admin');
  await run(page, settingsScenario, { LOGIN: 'admin' });
});

for (const who of ['admin', 'rukovod']) {
  test(`«Фонд и категории» под ${who}`, async ({ page }) => {
    await login(page, who);
    await run(page, fundScenario, { LOGIN: who });
  });
}

test('норматив: Табель и График — код смены из справочника, «Сбросить», отпросился, заявления', async ({ page }) => {
  await login(page, 'admin');
  await run(page, normsScenario, { LOGIN: 'admin' });
});

test('«График = 4 слоя»: один пункт меню, слои 0–3, «Номера», права по слоям', async ({ page }) => {
  await login(page, 'admin');
  await run(page, layersScenario, { DEMO_PASSWORD, ADMIN_PASSWORD, LOGIN: 'admin' });
});

/* Шахматка: путь менеджера (admin), «Мои гости» (ivanov), занятость без данных гостей (sluzhba) и просмотр (rukovod) */
for (const who of ['admin', 'ivanov', 'sluzhba', 'rukovod']) {
  test(`«Шахматка» под ${who}`, async ({ page }) => {
    test.setTimeout(900_000);
    if (who === 'ivanov') await page.setViewportSize({ width: 375, height: 812 });   // «Мои гости» — телефонный сценарий
    await login(page, who);
    await run(page, staysScenario, { DEMO_PASSWORD, ADMIN_PASSWORD, LOGIN: who });
  });
}

test('Мастер фонда сохраняет и перечитывает серию без площади', async ({ page }) => {
  await login(page, 'admin');
  const id = await page.evaluate(async () => {
    const { api } = await import('/static/js/core.js');
    const draft = await api('/api/stays/fund/draft', { method: 'POST', body: { valid_from: '2096-08-01' } });
    return draft.id;
  });
  try {
    await page.goto('/#/settings/stays_fund');
    await expect(page.locator('#fund-view')).toHaveValue('draft');
    await page.locator('[data-fund-tab=add]').click();
    await page.locator('#fund-series').click();
    const form = page.locator('#modal form');
    await form.locator('[name=start]').fill('101');
    await form.locator('[name=end]').fill('109');
    await form.locator('[name=prefix]').fill('ТестV2-');
    await form.locator('[name=rule]').selectOption('odd');
    await form.locator('[name=skip]').fill('105');
    await expect(page.locator('#series-summary')).toContainText('4 из 5');
    const [response] = await Promise.all([
      page.waitForResponse('**/api/stays/fund/draft/series'),
      page.locator('#series-save').click(),
    ]);
    expect(response.status()).toBe(200);
    await expect(page.locator('#series-save')).toHaveCount(0);
    const rows = await page.evaluate(async vid => {
      const { api } = await import('/static/js/core.js');
      const snap = await api('/api/stays/fund/snapshot?version_id=' + vid);
      return snap.units.filter(u => u.label.startsWith('ТестV2-'));
    }, id);
    expect(rows.map(u => u.label)).toEqual(['ТестV2-101', 'ТестV2-103', 'ТестV2-107', 'ТестV2-109']);
    expect(rows.every(u => u.area === null)).toBe(true);
  } finally {
    await page.evaluate(async vid => {
      const { api } = await import('/static/js/core.js');
      const snap = await api('/api/stays/fund/snapshot?version_id=' + vid);
      await api('/api/stays/fund/versions/' + vid + '?rev=' + snap.version.rev, { method: 'DELETE' });
    }, id);
  }
});
