export default function Tabs({ items, value, onChange, label, className = 'pill-tabs' }) {
  return (
    <div className={className} role="group" aria-label={label}>
      {items.map(([key, text]) => (
        <button key={key} type="button" aria-pressed={key === value} onClick={() => onChange(key)}>{text}</button>
      ))}
    </div>
  );
}
