export default function PageHead({ label, title, children, side, className = '' }) {
  return (
    <div className={`pagehead ${className}`}>
      <div>
        <div className="label">{label}</div>
        <h1>{title}</h1>
        <p>{children}</p>
      </div>
      {side}
    </div>
  );
}
