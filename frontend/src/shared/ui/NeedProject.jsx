import { Link } from 'react-router';

export default function NeedProject() {
  return (
    <section className="empty-card">
      <img src="/static/img/peach.webp" alt="" width="64" />
      <h3>먼저 제품 프로젝트를 만들어 주세요.</h3>
      <p>판매 국가와 제품 유형을 정하면 여기서 이어서 작업할 수 있어요.</p>
      <Link className="btn dark" to="/workspace?new=1">+ 새 제품 기획</Link>
    </section>
  );
}
