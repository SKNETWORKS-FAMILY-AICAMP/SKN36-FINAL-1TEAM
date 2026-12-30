// 모든 API 호출은 이 함수를 쓴다. 로그인 세션 쿠키와 CSRF 토큰을 알아서 처리한다.
const csrfToken = () =>
  document.cookie.split('; ').find((c) => c.startsWith('csrftoken='))?.split('=')[1] ?? '';

function errorMessage(data) {
  if (typeof data === 'string') return data;
  if (data && typeof data === 'object') {
    for (const value of Object.values(data)) {
      const message = errorMessage(value);
      if (message) return message;
    }
  }
  return '';
}

export async function api(path, { method = 'GET', body } = {}) {
  const response = await fetch(`/api/${path}`, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 401) {
    window.location.assign('/accounts/login/');
    throw new Error('로그인이 필요해요.');
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(errorMessage(data) || '요청을 처리하지 못했어요. 다시 시도해 주세요.');
    error.answered = data !== null; // Django가 직접 답한 오류인지, 중간에 끊긴 것인지 구분한다
    error.status = response.status;
    throw error;
  }
  return data;
}

export async function logout() {
  await fetch('/accounts/logout/', { method: 'POST', headers: { 'X-CSRFToken': csrfToken() } });
  window.location.assign('/');
}
