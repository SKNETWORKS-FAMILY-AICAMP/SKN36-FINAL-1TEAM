export function Field({ label, hint, ...props }) {
  return (
    <div className="field">
      <label htmlFor={props.name}>{label}{props.required && <em> *</em>}</label>
      <input id={props.name} {...props} />
      {hint && <small>{hint}</small>}
    </div>
  );
}

export function SelectField({ label, options, empty, ...props }) {
  return (
    <div className="field">
      <label htmlFor={props.name}>{label}{props.required && <em> *</em>}</label>
      <select id={props.name} {...props}>
        {empty && <option value="">{empty}</option>}
        {Object.entries(options).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
    </div>
  );
}
