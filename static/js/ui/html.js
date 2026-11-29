/* Шаблоны разметки: lit-html экранирует вставки по умолчанию (ADR-0013, раздел 7).
   Библиотека лежит в static/vendor/lit-html/ целиком, без сборки и внешних адресов.
   Экраны используют только этот вход; прямой innerHTML запрещён линтером. Разметку из строки
   (unsafeHTML) проект не вставляет нигде. */
import { Directive, directive } from '/static/vendor/lit-html/directive.js';
import { noChange } from '/static/vendor/lit-html/lit-html.js';

export { html, svg, nothing, render } from '/static/vendor/lit-html/lit-html.js';

/* При каждом render сверяем свойство элемента: обработчик может менять hidden до ответа сервера. */
export const liveHidden = directive(class extends Directive {
  update({ element }, [hidden]) {
    element.hidden = Boolean(hidden);
    return noChange;
  }
});

/* Корень для render() внутри контейнера, которым распоряжается не только шаблон. Остальной код вправе
   стереть содержимое раздела (при смене пользователя, при ошибке загрузки): lit хранит метки вывода в
   самом контейнере, и после innerHTML = '' следующий render() упал бы на оборванной метке
   («Cannot read properties of null (reading 'insertBefore')»). Корень создаётся заново, если его убрали. */
export function mount(host) {
  let root = host.querySelector(':scope > [data-lit-root]');
  if (!root) {
    host.replaceChildren();
    root = document.createElement('div');
    root.dataset.litRoot = '';
    root.style.display = 'contents';
    host.appendChild(root);
  }
  return root;
}
