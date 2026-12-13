/* Подключаем очистку разделов до первого запроса профиля.
   Повторный импорт по тому же URL не запускает модуль второй раз. */
import { startApp } from './app.js';
import { resetCars } from './modules/cars.js';
import { resetNight } from './modules/night.js';
import { resetSettings } from './modules/settings.js';
import { staysResetUserState } from './modules/stays_filters.js';
import { staysGuestsResetUserState } from './modules/stays_guests.js';
import { configureTaskContext } from './modules/task_context.js';

/* Ошибка загрузки задач не должна блокировать вход и карточки гостей.
   Загрузчик вызывается по ссылке на задачу или нажатию «Поставить задачу». */
const loadTaskActions = () => import('./modules/tasks.js');
configureTaskContext(loadTaskActions);

startApp(() => {
  staysResetUserState();
  staysGuestsResetUserState();
  resetCars();
  resetNight();
  resetSettings();
}, loadTaskActions);
