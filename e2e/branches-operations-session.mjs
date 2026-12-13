// Выход в другой вкладке меняет localStorage до доставки события storage.
// Воспроизводим узкий интервал между проверкой в api() и продолжением await у вызывающего.
// Сам запрос, чтение тела и обе проверки принадлежности ответа остаются настоящими.
export async function signOutAfterResponse(page, path) {
  await page.evaluate(path => {
    const read = Response.prototype.text;
    Response.prototype.text = function () {
      const body = read.call(this);
      if (this.url && new URL(this.url).pathname === path) {
        Response.prototype.text = read;
        body.then(() => queueMicrotask(() => {
          localStorage.setItem('butler.auth-context.v1', JSON.stringify({ context: null, eventId: crypto.randomUUID() }));
        }));
      }
      return body;
    };
  }, path);
}
