/* Синхронно забираем фрагмент до загрузки приложения и его маршрутизатора. */
globalThis.takeSecurityLink = (() => {
  const match = /^#(email|invite|recover)=([A-Za-z0-9_-]{1,128})$/.exec(location.hash);
  if (match) history.replaceState(null, '', location.pathname + location.search);
  let pending = match && { mode: match[1], token: match[2] };
  return () => {
    const result = pending;
    pending = null;
    return result;
  };
})();
