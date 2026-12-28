export function Field({ label, ...props }) {
  return <div className="field"><label htmlFor={props.name}>{label}</label><input id={props.name} {...props} /></div>;
}

export function SelectField({ label, options, empty, ...props }) {
  return (
    <div className="field">
      <label htmlFor={props.name}>{label}</label>
      <select id={props.name} {...props}>
        {empty && <option value="">{empty}</option>}
        {Object.entries(options).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
    </div>
  );
}
