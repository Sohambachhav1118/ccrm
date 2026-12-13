import { useEffect, useRef } from "react";
import { Link, useLocation } from "react-router-dom";
import { useApp } from "../app";
import { Crumbs } from "../parts";

/** Boxes keep their own text, so a form sent back still shows everything typed. */
function Input({ field, ...rest }) {
  const { name, type, value } = field;
  const common = { id: `id_${name}`, name, required: field.required, ...field.limits, ...rest };
  if (type === "textarea") return <textarea {...common} cols="40" rows="10" defaultValue={value} />;
  if (type === "checkbox") return <input {...common} type="checkbox" defaultChecked={value} />;
  if (type === "select") {
    return (
      <select {...common} defaultValue={value}>
        {field.choices.map(([choice, text]) => <option key={choice} value={choice}>{text}</option>)}
      </select>
    );
  }
  if (type === "file") {
    return (
      <>
        {field.kept && (
          <span className="kept">{field.kept}
            {!field.required && <label><input type="checkbox" name={`${name}-clear`} id={`${name}-clear_id`} /> Remove</label>}
          </span>
        )}
        <input {...common} type="file" accept={field.accept} />
      </>
    );
  }
  return <input {...common} type={type} defaultValue={value} />;
}

function Field({ field }) {
  const id = `id_${field.name}`;
  const wrong = field.errors.map((text, n) => ({ text, id: `${id}_error${n || ""}` }));
  const about = [...(field.help ? [`${id}_helptext`] : []), ...wrong.map((error) => error.id)].join(" ");
  return (
    <div className={`field ${field.type}`}>
      <label htmlFor={id}>{field.label}{!field.required && field.type !== "checkbox" && <> <span>optional</span></>}</label>
      <Input field={field} aria-describedby={about || undefined} aria-invalid={wrong.length > 0 || undefined} />
      {field.help && <p className="help" id={`${id}_helptext`}>{field.help}</p>}
      {wrong.map((error) => <p key={error.id} className="wrong" id={error.id}>{error.text}</p>)}
    </div>
  );
}

function Sheet({ data, address }) {
  const { act, busy } = useApp();
  const { pathname, search } = useLocation();
  const banner = useRef(null);
  useEffect(() => { banner.current?.focus(); }, [data]);

  // After a save this form stays up until the next page arrives. A second click then would save it twice.
  const leaving = pathname + search !== address;
  const save = (event) => {
    event.preventDefault();
    act(address, new FormData(event.currentTarget));
  };
  return (
    <div className="narrow">
      <Crumbs items={data.crumbs} />
      <h1>{data.title}</h1>
      <form className="record" noValidate onSubmit={save}>
        <input type="hidden" name="seen" id="id_seen" value={data.seen} />
        {data.sent_back && (
          <div className="note error" role="alert" tabIndex={-1} ref={banner}>
            {(data.errors.length > 0 ? data.errors : ["Nothing was saved yet. Fix the fields marked below."])
              .map((text) => <p key={text}>{text}</p>)}
          </div>
        )}
        {data.fields.map((field) => <Field key={field.name} field={field} />)}
        <div className="finishing">
          <button className="button" disabled={busy || leaving}>{data.button}</button>
          <Link to={data.cancel}>Cancel</Link>
        </div>
      </form>
    </div>
  );
}

// Two forms can share a path and differ only in the query, so each address gets its own boxes.
export default function Form(props) {
  return <Sheet key={props.address} {...props} />;
}
