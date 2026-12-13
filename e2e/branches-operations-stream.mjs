// Заголовки уже получены. Воспроизводим ошибку чтения тела на границе браузерного API.
// У DOMException допустимо пустое message. Браузер всё равно сообщает имя ошибки.
export async function breakNextResponse(page, path) {
  await page.evaluate(path => {
    const read = Response.prototype.text;
    Response.prototype.text = function () {
      if (!this.url || new URL(this.url).pathname !== path) return read.call(this);
      Response.prototype.text = read;
      return Promise.reject(new DOMException('', 'NetworkError'));
    };
  }, path);
}
