/* Общие помощники сценариев: вход под демо-учёткой и сбор ошибок. */
export const DEMO_PASSWORD = process.env.DEMO_PASSWORD;
export const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD;
export const loginPassword = username => username === 'admin' ? ADMIN_PASSWORD : DEMO_PASSWORD;

/** Ошибки с момента вызова: исключения страницы, ошибки консоли и ответы сервера 5xx.
    Ответы 4xx (401 до входа, 403/404 для роли без данных раздела) — штатные ответы API, их
    разбирает код интерфейса; браузер пишет их в консоль сам («Failed to load resource»),
    поэтому такие строки не считаются ошибкой кода. */
export function watchErrors(page) {
  const errors = [];
  page.on('pageerror', e => errors.push(`pageerror: ${e.message}`));
  page.on('console', m => {
    if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) errors.push(`console: ${m.text()}`);
  });
  page.on('response', r => { if (r.status() >= 500) errors.push(`${r.status()} ${r.url()}`); });
  return errors;
}

/** Войти через форму входа и дождаться, пока приложение откроет стартовый экран «Сегодня»: пока
    enterApp() не закончил, его navigate() перебил бы раздел, открытый сценарием. */
export async function login(page, username) {
  await page.goto('/');
  const code = factorCode(username, page);
  await page.locator('#login-username').fill(username);
  await page.locator('#login-password').fill(loginPassword(username));
  await page.locator('#login-form button[type=submit]').click();
  await finishFactor(page, code);
  await page.locator('#app:not(.hidden)').waitFor();
  await page.locator('#view-today.active').waitFor();
}

import { execFileSync } from 'node:child_process';
import { test } from '@playwright/test';

export function factorCode(username, page, mode = 'current') {
  const origin = page ? page.url() : test.info().project.use.baseURL;
  const offset = Number(new URL(origin).port) - Number(process.env.E2E_PORT || 8180);
  const db = ['e2e', 'e2e_scn', 'e2e_night'][offset];
  if (!db) throw new Error('Неизвестная база сценария');
  return execFileSync('python3', ['tools/e2e_factors.py', username, db, mode], { encoding: 'utf8' }).trim();
}

export async function finishFactor(page, code) {
  await page.locator('#factor-code').fill(code);
  await page.locator('#factor-form button[type=submit]').click();
}

export async function apiLogin(request, username, password = loginPassword(username)) {
  const code = factorCode(username);
  const entered = await request.post('/api/auth/login', { data: { username, password } });
  if (!entered.ok()) return entered;
  const { cookies } = await request.storageState();
  const csrf = cookies.find(c => c.name === 'tt_csrf').value;
  return request.post('/api/auth/factor/verify', { data: { code }, headers: { 'X-CSRF-Token': csrf } });
}
