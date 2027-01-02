import { COUNTRIES } from '../../shared/catalog';
import { namesOf, pick } from '../ingredient-lab/ingredients';

export const TYPES = { marketing: '마케팅 기획서', product: '상품 기획서' };
const TODO = '확인 필요';
const FIXED = ['판매 국가', '판매 시장', '제품 유형', '희망 성분', '총 예산', '희망 수량', '용량', '출시일'];
const NEXT = '후속 작업';

const unit = (value, text) => (value == null ? TODO : `${value.toLocaleString()}${text}`);

// 기획서 한 장의 내용. 저장할 때도 이 모양 그대로 남긴다.
export function makeBrief(type, project, draft) {
  const c = project.conditions;
  const country = COUNTRIES[c.market_country];
  const ingredients = namesOf(pick(draft.bench));
  const rows = type === 'product'
    ? { '판매 국가': country, '제품 유형': c.product_type, '희망 성분': ingredients || TODO, '총 예산': unit(c.budget, '만원'), '희망 수량': unit(c.quantity, '개'), 용량: unit(c.volume_ml, 'ml'), 출시일: c.launch_date ?? TODO, '추가 요구사항': TODO, [NEXT]: '원료 등급·함량·pH·제형 안정성 및 국가 규제 확인, 제조사 견적과 샘플 평가 기준 협의' }
    : { '판매 시장': country, '제품 콘셉트': [c.product_type, ingredients].filter(Boolean).join(' · '), '첫 고객': TODO, '핵심 메시지': `${TODO} · 제품의 사용 목적과 입증 자료를 토대로 작성`, '가격 전략': '실제 경쟁 상품 가격 및 제조 견적 확인 후 설정', '우선 채널': `${TODO} · 현지 온라인 판매 플랫폼 비교`, [NEXT]: '현지 소비자 조사와 경쟁 제품 분석, 광고 표현 및 표시사항 검토' };
  return { type, title: project.product_name, country: c.market_country, rows: { ...rows, ...draft.edits[type] } };
}

// 채팅 문장을 기획서 수정으로 바꾼다. { edits, reply }를 돌려준다. 수정 요청이 아니면 null이다.
export function editBrief(question, brief) {
  const { type, rows } = brief;
  const change = (field, value) => ({ edits: { [field]: value }, reply: `문구를 기획서에 바로 반영했어요.\n바뀐 항목: ${field}\n아직 문서로 저장하기 전이에요.` });
  const append = (text) => (rows[NEXT].includes(text) ? { reply: '이미 후속 작업에 들어 있어요.' } : change(NEXT, `${rows[NEXT]} · ${text}`));

  if (question === '사용감 강조') return change(type === 'product' ? '추가 요구사항' : '제품 콘셉트', '저향·산뜻한 사용감을 목표로 하되, 실제 향과 사용감은 샘플 평가로 확인');
  if (question === '샘플 평가') return append('샘플의 향, 발림성, 흡수감, 끈적임 및 제형 안정성 평가 기준을 제조사와 협의');
  if (question === '현지 마케팅') return append('현지 핵심 고객 가설, 판매 채널, 광고 문구 근거, 경쟁 제품 가격을 검토');
  if (question === '기획서 재생성') return { reply: '현재 개발 조건과 실험대 성분으로 기획서를 다시 정리했어요. 직접 고친 문구는 유지했어요.' };

  const [, name, value] = question.match(/^(.+?)\s*[:：=]\s*(.+)$/s) ?? [];
  const field = Object.keys(rows).find((key) => key.replaceAll(' ', '') === name?.replaceAll(' ', ''));
  if (FIXED.includes(field)) return { reply: '판매 국가·유형·수량 등은 위쪽 ‘개발 조건 수정’에서, 성분은 성분 랩실에서 바꿔 주세요.' };
  if (field) return change(field, value.trim());
  if (!name) return null;
  return { reply: `수정할 항목과 새 문장을 알려주세요.\n예: ${type === 'product' ? '추가 요구사항: 산뜻한 사용감' : '핵심 메시지: 매일 가벼운 수분 케어'}` };
}
