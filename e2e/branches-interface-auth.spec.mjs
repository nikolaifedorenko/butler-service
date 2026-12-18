import { expect, test } from './fixtures.mjs';
import { click, open, prepare } from './worktime.mjs';

test.use({ serviceWorkers: 'block' });

import { DEMO_PASSWORD } from './helpers.mjs';

// Выход из параллельной вкладки между проверкой ответа в api() и его применением экраном.
// Для Promise.all ждём, пока прочитают оба ответа.
async function logoutAfterRead(page, paths) {
  await page.evaluate(async paths => {
    const { publishAuthContext } = await import('/static/js/core.js');
    const pending = new Set(paths);
    const fetch = window.fetch;
    window.fetch = async (...args) => {
      const response = await fetch(...args);
      const { pathname: path, search } = new URL(response.url);
      if (path === '/api/punches' && search) return response;
      if (pending.has(path)) {
        const body = await response.text();
        response.text = async () => {
          if (pending.delete(path) && !pending.size) {
            queueMicrotask(() => queueMicrotask(() => publishAuthContext()));
          }
          return body;
        };
      }
      return response;
    };
  }, paths);
}

for (const paths of [['employees', 'shift-types'], ['departments', 'subdivisions'], ['docs/kinds'], ['shift-types/tabel-codes'], ['selfcheck']]) {
  test('выход перед применением ответа ' + paths.join(', '), async ({ page }) => {
    await prepare(page);
    await logoutAfterRead(page, paths.map(path => '/api/' + path));
    await page.evaluate(async boot => {
      const app = await import('/static/js/app.js');
      await (boot ? app.bootApp() : app.loadDirectory());
    }, paths[0] === 'selfcheck');
    await expect(page.locator('#login-screen')).toBeVisible();
    await expect(page.locator('#schema-banner')).toBeHidden();
    expect(await page.evaluate(() => {
      const { employees, departments, docKinds, tabelCodes } = window.state;
      return [employees, departments, docKinds, tabelCodes];
    })).toEqual([[], [], [], []]);
  });
}

test('выход после получения профиля отменяет возврат из режима сотрудника', async ({ page }) => {
  await prepare(page);
  await page.evaluate(async () => {
    const { renderUserChip } = await import('/static/js/app.js');
    window.state.user.impersonated = true;
    renderUserChip();
  });
  await page.route('**/api/auth/impersonate/stop', async r => {
    const user = await page.evaluate(() => {
      document.cookie = 'tt_auth_context=next; path=/';
      return window.state.user;
    });
    await r.fulfill({ json: { user, auth_context: 'next' } });
  });
  await page.route('**/api/auth/me', r => r.fulfill({ json: { auth_context: 'next' } }));
  await logoutAfterRead(page, ['/api/auth/me']);
  await click(page, '#stop-impersonation');
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('#toast-host')).not.toContainText('Вы вернулись');
});

for (const mode of ['logout', 'mismatch', 'verified']) {
  test('повторная проверка профиля при смене пароля, вариант ' + mode, async ({ page }) => {
    await prepare(page);
    const logout = mode === 'logout';
    const profile = await (await page.request.get('/api/auth/me')).json();
    await page.route('**/api/auth/context', r => r.fulfill({ status: 401, json: {} }));
    if (logout) await logoutAfterRead(page, ['/api/auth/change-password']);
    await page.route('**/api/auth/change-password', async r => {
      await page.evaluate(async () => {
        const { authContextIsCurrent, authContextSnapshot } = await import('/static/js/core.js');
        document.cookie = 'tt_auth_context=rotated; path=/';
        authContextIsCurrent(authContextSnapshot());
      });
      await r.fulfill({ json: { auth_context: 'rotated' } });
    });
    await page.route('**/api/auth/me', r => r.fulfill({ json: {
      ...profile, auth_context: mode === 'verified' ? 'rotated' : 'other',
    } }));
    await click(page, '#change-pass-btn');
    await page.locator('#cp-old').fill(DEMO_PASSWORD);
    for (const id of ['#cp-new', '#cp-new2']) await page.locator(id).fill('test-replacement');
    const [response] = await Promise.all([page.waitForResponse(logout ? '**/api/auth/change-password' : '**/api/auth/me'),
      click(page, '#modal [data-save]')]);
    await response.finished();
    if (mode === 'verified') {
      await expect(page.locator('#view-today.active')).toBeVisible();
      await expect(page.locator('#toast-host')).toContainText('Пароль изменён');
    } else {
      await expect(page.locator('#login-screen')).toBeVisible();
      await expect(page.locator('#toast-host')).not.toContainText('Пароль изменён');
    }
  });
}

for (const result of ['logout', 'offline', 'rights']) {
  test('пока загружается модуль задачи, доступ отозван, вариант ' + result, async ({ page }) => {
    await prepare(page);
    await page.route('**/api/auth/me', async r => {
      const me = await (await r.fetch()).json();
      await r.fulfill({ json: { ...me, permissions: ['tasks.assign'] } });
    });
    const gate = Promise.withResolvers();
    const tasks = '**/static/js/modules/tasks.js';
    await page.route(tasks, async r => {
      await gate.promise;
      return result === 'offline' ? r.abort() : r.continue();
    });
    const [request] = await Promise.all([page.waitForRequest(tasks), page.goto('/?task=38', { waitUntil: 'commit' })]);
    try {
      await page.waitForFunction(() => window.state?.user && !location.search);
      await page.evaluate(async result => {
        if (result === 'rights') (await import('/static/js/app.js')).applyMe({});
        else (await import('/static/js/core.js')).publishAuthContext();
      }, result);
    } finally { gate.resolve(); }
    await request.response();
    await expect(page.locator(result === 'rights' ? '#view-today.active' : '#login-screen')).toBeVisible();
    await expect(page.locator('#toast-host')).not.toContainText('Не удалось открыть задачу');
  });
}

test('выход после получения отметки не открывает окно переработки', async ({ page }) => {
  await prepare(page, 'ivanov');
  await page.route('**/api/punches/status', r => r.fulfill({ json: {
    on_shift: true, session_start: '2026-12-05T09:00:00', now: '2026-12-05T11:00:00', today: '2026-12-05',
  } }));
  await page.route('**/api/punches', r => r.fulfill({ json: {
    status: { on_shift: false }, message: 'Уход подтверждён', punch: { id: 801, kind: 'OUT' },
  } }));
  await logoutAfterRead(page, ['/api/punches']);
  await open(page, 'me');
  await click(page, '#punch-btn');
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('#modal-backdrop')).toBeHidden();
  await expect(page.locator('#toast-host')).not.toContainText('Уход подтверждён');
});

test('чтение пустой ошибки транспорта не оставляет индикатор загрузки доски и журнала', async ({ page }) => {
  await prepare(page);
  await page.evaluate(() => {
    const fetch = window.fetch;
    window.fetch = async (...args) => {
      const response = await fetch(...args);
      if (['/api/presence/board', '/api/punches'].includes(new URL(response.url).pathname)) {
        response.text = async () => { throw new Error(); };
      }
      return response;
    };
  });
  await open(page, 'marks');
  await expect(page.locator('#view-marks')).toContainText('Error');
  await expect(page.locator('#pj-body')).toContainText('Error');
});

test('выход до обновления журнала после отмены отметки не восстанавливает его в закрытой оболочке', async ({ page }) => {
  await prepare(page);
  const punches = '**/api/punches';
  const entry = { employee: 'Миронов', kind: 'OUT', id: 731, ts: '2026-04-03T18:15:00', source: 'manual' };
  await page.route(punches + '?*', r => r.fulfill({ json: [entry] }));
  await page.route(punches + '/731', r => r.fulfill({ json: {} }));
  await open(page, 'marks');
  await click(page, '[data-pj-del="731"]');
  await logoutAfterRead(page, ['/api/punches/731']);
  await click(page, '#modal [data-yes]');
  await expect(page.locator('#login-screen')).toBeVisible();
  await expect(page.locator('#view-marks')).toBeEmpty();
});

test('завершение запроса первого профиля не снимает блокировку новой отметки', async ({ page }) => {
  await prepare(page, 'ivanov');
  const url = '**/api/punches';
  const gates = [Promise.withResolvers(), Promise.withResolvers()];
  let count = 0;
  const status = { today: '2026-12-05', on_shift: false, now: '2026-12-05T09:00:00' };
  await page.route('**/api/punches/status', r => r.fulfill({ json: status }));
  await page.route(url, async r => {
    const index = count++;
    await gates[index].promise;
    await r.fulfill({ json: { status, message: 'Сохранена отметка ' + index } });
  });
  const send = () => Promise.all([page.waitForRequest(url), page.locator('#punch-btn').press('Enter')]);
  await open(page, 'me');
  try {
    const [first] = await send();
    const profile = await page.evaluate(async () => {
      const { switchImpersonation } = await import('/static/js/app.js');
      const { authContextSnapshot, state } = await import('/static/js/core.js');
      return switchImpersonation({ auth_context: authContextSnapshot().context, user: state.user }, 'me');
    });
    expect(profile).toBe(true);
    await expect(page.locator('#punch-btn')).toBeEnabled();
    await send();
    gates[0].resolve();
    await (await first.response()).finished();
    // Пока идёт второй запрос, повторная загрузка экрана не рисует активную кнопку.
    await page.evaluate(async () => (await import('/static/js/modules/me.js')).loadMe());
    await expect(page.locator('#punch-btn')).toBeDisabled();
    await expect(page.locator('#toast-host')).not.toContainText('Сохранена отметка 0');
  } finally { for (const gate of gates) gate.resolve(); }
  await expect(page.locator('#toast-host')).toContainText('Сохранена отметка 1');
  expect(count).toBe(2);
});

for (const [view, endpoint, cache] of [
  ['schedule', '/api/schedule', 'grid'], ['timesheet', '/api/tabel', 'tabel'],
  ['mgmt', '/api/mgmt', 'mgmt'], ['fact', '/api/fact/month', 'factMonth'],
]) {
  test('выход до сохранения ответа не возвращает данные прежней учётной записи, слой ' + view, async ({ page }) => {
    await prepare(page);
    await logoutAfterRead(page, [endpoint]);
    await open(page, view);
    await expect(page.locator('#login-screen')).toBeVisible();
    const empty = await page.evaluate(key => window.state[key] === null, cache);
    expect(empty).toBe(true);
  });
}

test('после выхода не сохраняется словарь, запрошенный при открытии графика', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/shift-types', r => r.fulfill({ json: [] }));
  await page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
  await page.route('**/api/shift-types', r => r.fulfill({ json: [{ id: 12, name: 'Дневная' }] }));
  await logoutAfterRead(page, ['/api/shift-types']);
  await open(page, 'schedule');
  await expect(page.locator('#login-screen')).toBeVisible();
  expect(await page.evaluate(() => window.state.shiftTypes)).toEqual([]);
});

test('ответ справочника в сессиях Факта после выхода не меняет профиль', async ({ page }) => {
  await prepare(page);
  await page.route('**/api/employees', r => r.fulfill({ json: [] }));
  await page.evaluate(async () => (await import('/static/js/app.js')).loadDirectory());
  await open(page, 'fact');
  await page.route('**/api/employees', r => r.fulfill({ json: [{ id: 92, full_name: 'Петров Иван' }] }));
  await logoutAfterRead(page, ['/api/employees']);
  await click(page, '#fc-mode [data-mode=sessions]');
  await expect(page.locator('#login-screen')).toBeVisible();
  expect(await page.evaluate(() => [window.state.employees, window.state.factEmp])).toEqual([[], null]);
});

test('поздняя ошибка статуса не заменяет свежие отметки', async ({ page }) => {
  await prepare(page, 'ivanov');
  await open(page, 'me');
  const button = page.locator('#view-me #punch-btn');
  await expect(button).toBeVisible();
  const first = Promise.withResolvers();
  const release = Promise.withResolvers();
  const url = '**/api/punches/status';
  const refresh = () => page.evaluate(async () => (await import('/static/js/modules/me.js')).loadMe());
  await page.route(url, route => route.fulfill({
    json: { today: '2026-12-05', on_shift: false, now: '2026-12-05T09:00:00' },
  }));
  await page.route(url, async route => {
    first.resolve();
    await release.promise;
    await route.fulfill({ status: 422, json: { detail: 'Не удалось загрузить прежние отметки' } });
  }, { times: 1 });
  const pending = refresh();
  try {
    await first.promise;
    await refresh();
    await expect(button).toContainText('Пришёл на работу');
  } finally {
    release.resolve();
    await pending;
  }
  await expect(button).toContainText('Пришёл на работу');
  await expect(page.locator('#view-me')).not.toContainText('Не удалось загрузить прежние отметки');
});

test('актуальная ошибка статуса видна в личных отметках', async ({ page }) => {
  await prepare(page, 'ivanov');
  await page.route('**/api/punches/status', route => route.fulfill({
    status: 422, json: { detail: 'Не удалось прочитать отметки сотрудника' },
  }));
  await open(page, 'me');
  await expect(page.locator('#view-me')).toContainText('Не удалось прочитать отметки сотрудника');
  await expect(page.locator('#view-me #punch-btn')).toHaveCount(0);
});
