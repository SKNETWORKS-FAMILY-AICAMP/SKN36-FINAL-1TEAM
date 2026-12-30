import { useEffect, useRef } from 'react';

// 브라우저 기본 <dialog>를 쓴다. Esc 닫기와 포커스 이동을 브라우저가 처리한다.
export default function Modal({ title, eyebrow, onClose, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog.open) dialog.showModal();
    return () => dialog.close();
  }, []);

  return (
    <dialog ref={ref} className="modal" aria-label={title} onCancel={(e) => { e.preventDefault(); onClose(); }}
      onClick={(e) => e.target === ref.current && onClose()}>
      <div className="modal-box">
        <div className="row">
          {eyebrow ? <span className="label rose">{eyebrow}</span> : <h3>{title}</h3>}
          <button className="btn ghost" type="button" aria-label="닫기" onClick={onClose}>×</button>
        </div>
        {eyebrow && <h2>{title}</h2>}
        {children}
      </div>
    </dialog>
  );
}
