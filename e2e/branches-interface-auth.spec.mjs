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
      if (search) return response;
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

for (const logout of [true, false]) {
  test('изменение сессии в ходе смены пароля, выход ' + logout, async ({ page }) => {
    await prepare(page);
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
    await page.route('**/api/auth/me', r => r.fulfill({ json: { auth_context: 'other' } }));
    await click(page, '#change-pass-btn');
    await page.locator('#cp-old').fill(DEMO_PASSWORD);
    for (const id of ['#cp-new', '#cp-new2']) await page.locator(id).fill('test-replacement');
    const [response] = await Promise.all([page.waitForResponse(logout ? '**/api/auth/change-password' : '**/api/auth/me'),
      click(page, '#modal [data-save]')]);
    await response.finished();
    await expect(page.locator('#login-screen')).toBeVisible();
    await expect(page.locator('#toast-host')).not.toContainText('Пароль изменён');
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
