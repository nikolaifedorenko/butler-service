import { api, authContextIsCurrent, authContextSnapshot, subscribeBeforeAuthChange } from '../core.js';

export const reservationEditLeasePath = id => `/api/stays/reservations/${id}/edit-lease`;
const EDIT_RENEW_MS = 30_000;

export async function acquireReservationEditLease(id) {
  const auth = authContextSnapshot();
  const path = reservationEditLeasePath(id);
  const { token } = await api(path, { method: 'POST', silent: true });
  let timer, unsubscribe, showError;
  let closed = false, lost = false, renewing = false;

  function reportConflict(error) {
    if (!error.payload?.edit_lease || closed) return;
    lost = true;
    clearInterval(timer);
    showError?.(error.message);
  }

  async function renew() {
    if (closed || lost || renewing || !authContextIsCurrent(auth)) return;
    renewing = true;
    try {
      await api(path, { method: 'PUT', body: { token }, silent: true });
    } catch (error) {
      reportConflict(error);
    } finally {
      renewing = false;
    }
  }

  function stop() {
    if (closed) return false;
    closed = true;
    clearInterval(timer);
    unsubscribe?.();
    document.removeEventListener('visibilitychange', renew);
    window.removeEventListener('pagehide', onPageHide);
    return true;
  }

  function release() {
    if (!stop() || !authContextIsCurrent(auth)) return;
    return api(path, { method: 'DELETE', body: { token }, keepalive: true, allow401: true, silent: true, timeout: 2_000 })
      .catch(() => {});
  }

  function onPageHide(event) {
    if (event.persisted) showError('Редактирование завершено. Откройте бронь заново.');
    void release();
  }

  return {
    token, release, consume: stop, reportConflict,
    mount(onError) {
      showError = onError;
      timer = setInterval(renew, EDIT_RENEW_MS);
      document.addEventListener('visibilitychange', renew);
      window.addEventListener('pagehide', onPageHide);
      unsubscribe = subscribeBeforeAuthChange(() => {
        showError('Редактирование завершено перед сменой сессии. Откройте бронь заново.');
        return release();
      });
    },
  };
}
