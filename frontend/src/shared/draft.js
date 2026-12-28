import { useState } from 'react';

// 실험대, 실험 노트, 문서의 임시 저장소. 지금은 이 브라우저에만 남는다.
// TODO: Django에 저장 API가 생기면 useDrafts 안쪽만 바꾼다. 화면은 그대로 쓸 수 있다.
export const EMPTY_DRAFT = { bench: [], notes: [], noteFolders: [], docs: [], docFolders: [], edits: {} };

const storageKey = (userId) => `fitch-drafts-${userId}`;

function read(userId) {
  try {
    return JSON.parse(localStorage.getItem(storageKey(userId))) ?? {};
  } catch {
    return {};
  }
}

// http 주소에서도 동작하도록 crypto.randomUUID 대신 쓴다.
export const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

export const clearDrafts = (userId) => localStorage.removeItem(storageKey(userId));

export function useDrafts(userId) {
  const [drafts, setDrafts] = useState(() => read(userId));

  function updateDraft(projectId, change) {
    const current = { ...EMPTY_DRAFT, ...drafts[projectId] };
    const next = { ...drafts, [projectId]: { ...current, ...change } };
    setDrafts(next);
    try {
      localStorage.setItem(storageKey(userId), JSON.stringify(next));
    } catch {
      return false; // 저장 공간이 없어도 화면은 계속 쓸 수 있다.
    }
    return true;
  }

  const draftOf = (projectId) => ({ ...EMPTY_DRAFT, ...drafts[projectId] });
  return { draftOf, updateDraft };
}

// 프로젝트가 지금 어디까지 왔는지
export function progressOf(draft) {
  if (draft.docs.some((d) => d.final)) return { percent: 100, next: '제조사 문의' };
  if (draft.docs.length) return { percent: 75, next: '기획서 확정' };
  if (draft.bench.length) return { percent: 50, next: '기획서 작성' };
  return { percent: 25, next: '성분 선택' };
}
