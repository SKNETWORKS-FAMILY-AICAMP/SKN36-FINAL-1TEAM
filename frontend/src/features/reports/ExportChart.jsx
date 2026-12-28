import { EXPORTS, EXPORT_MONTHS } from './exports';

export default function ExportChart({ country }) {
  const data = EXPORTS[country];
  if (!data) return <div className="export"><p>이 국가는 수출 비교 대상이 아니라서 수출 예측이 없어요.</p></div>;

  const average = data.values.slice(-3).reduce((a, b) => a + b, 0) / 3;
  const all = [...data.values, average, average, average];
  const max = Math.max(...all) * 1.15;
  const power = 10 ** Math.floor(Math.log10(max / 4));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * power).find((n) => n * 4 >= max);
  const x = (i) => 71 + i * 59;
  const y = (v) => 186 - (150 * v) / (step * 4);
  const points = (from, to) => all.slice(from, to).map((v, i) => `${x(from + i)},${y(v)}`).join(' ');

  return (
    <div className="export">
      <div className="legend"><span><i />실측</span><span><i className="dash green" />예측 (최근 3개월 평균)</span></div>
      <svg viewBox="0 0 570 220" role="img" aria-label="월별 수출금액 실측 6개월과 예측 3개월">
        <rect x={x(5) + 29} y="16" width="178" height="171" rx="5" fill="#f6ecef" />
        {[0, 1, 2, 3, 4].map((n) => <g key={n}><line x1="66" x2="553" y1={y(n * step)} y2={y(n * step)} stroke="#e5dce0" /><text x="60" y={y(n * step) + 4} textAnchor="end">{(n * step).toLocaleString()}</text></g>)}
        <polyline points={points(0, 6)} fill="none" stroke="#a56b86" strokeWidth="2.7" strokeLinejoin="round" />
        <polyline points={points(5, 9)} fill="none" stroke="#648c75" strokeWidth="2.7" strokeDasharray="6 5" />
        {all.map((v, i) => <g key={EXPORT_MONTHS[i]}><circle cx={x(i)} cy={y(v)} r="3.2" fill={i > 5 ? '#fff' : '#a56b86'} stroke={i > 5 ? '#648c75' : '#a56b86'}><title>{EXPORT_MONTHS[i]}: {Math.round(v).toLocaleString()}천 달러 ({i > 5 ? '예측' : '실측'})</title></circle><text x={x(i)} y="205" textAnchor="middle">{EXPORT_MONTHS[i]}</text></g>)}
      </svg>
      <p className="hint">단위: 천 미국 달러 · 실측 기준월: 2026년 11월<br />출처: 화면설계서에 실린 관세청 수출 통계 (HS 3304991000). 국가 전체 기초화장품 수출금액이며 특정 제품 판매량이 아닙니다.</p>
    </div>
  );
}
