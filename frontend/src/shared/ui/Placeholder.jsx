// 담당자가 실제 화면을 만들면 main.jsx에서 이 컴포넌트를 바꿔 끼운다.
export default function Placeholder({ title, spec }) {
  return (
    <>
      <h1>{title}</h1>
      <section className="card"><p className="muted">화면 준비 중 · 화면설계서 {spec}</p></section>
    </>
  );
}
