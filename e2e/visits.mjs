import { expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

export const click = (page, selector) => page.locator(selector).click();
export const toast = (page, message) => expect(page.locator('#toast-host')).toContainText(message);
export const fail = (route, detail, status = 422) => route.fulfill({ status, json: { detail } });
export const open = (page, view = 'stays') => page.evaluate(v => window.navigate(v), view);
export const tab = (page, name) => click(page, '#view-stays [data-stab="' + name + '"]');
export async function prepare(page, user = 'admin') {
  await login(page, user);
  await page.route('**/api/**', route => route.request().method() === 'GET'
    ? route.continue() : fail(route, 'Запись не предусмотрена сценарием'));
}
