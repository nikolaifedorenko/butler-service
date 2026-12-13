/* Подключаем очистку разделов до первого запроса профиля.
   Повторный импорт по тому же URL не запускает модуль второй раз. */
import { startApp } from './app.js';
import { resetCars } from './modules/cars.js';
import { resetNight } from './modules/night.js';
import { resetSettings } from './modules/settings.js';
import { staysResetUserState } from './modules/stays_filters.js';
import { staysGuestsResetUserState } from './modules/stays_guests.js';

startApp(() => {
  staysResetUserState();
  staysGuestsResetUserState();
  resetCars();
  resetNight();
  resetSettings();
});
