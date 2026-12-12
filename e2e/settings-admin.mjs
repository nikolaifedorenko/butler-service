import { expect } from './fixtures.mjs';
import { login } from './helpers.mjs';

export async function prepareAdmin({ page }) {
  await login(page, 'admin');
  await page.route('**/api/**', route => route.request().method() === 'GET'
    ? route.continue() : fail(route, 'Запись не предусмотрена сценарием'));
}

export const toast = (page, text) => expect(page.locator('#toast-host')).toContainText(text);
export const fail = (route, detail) => route.fulfill({ status: 422, json: { detail } });
export const click = (page, selector) => page.locator(selector).click();
export const open = (page, screen) => page.goto('/#/settings/' + screen);
