import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Icon, Pages, Table, useAddress } from "../parts";

/** The query in the address bar, or null while this screen waits for the next page to replace it. */
function useQuery(address) {
  const { pathname, search } = useLocation();
  const [path, shown] = address.split("?");
  const query = new URLSearchParams(search);
  // Picking a college leads from the search to the form at the same path.
  const leaving = pathname !== path || query.get("college") !== new URLSearchParams(shown).get("college");
  return leaving ? null : query;
}

/** The search row. It searches once typing stops, or on Enter, and keeps the search in the address. */
export function Find({ label, address, found, autoFocus, children }) {
  const query = useQuery(address);
  const change = useAddress();
  const navigate = useNavigate();
  const asked = (query ?? new URLSearchParams(address.split("?")[1])).get("q")?.trim() ?? "";
  const [text, setText] = useState(asked);
  const sent = useRef(asked);

  // Back, forward and links set the box. Our own search coming back does not: more may have been typed since.
  useEffect(() => {
    if (asked === sent.current) return;
    sent.current = asked;
    setText(asked);
  }, [asked]);

  const waiting = query !== null && text.trim() !== asked;
  const next = change({ q: text.trim(), page: null });
  const search = () => {
    if (!waiting) return;
    sent.current = text.trim();
    navigate(next, { replace: true });
  };
  useEffect(() => {
    const timer = setTimeout(search, 300);
    return () => clearTimeout(timer);
  }, [waiting, next]);

  return (
    <form className="filters" role="search" onSubmit={(event) => { event.preventDefault(); search(); }}>
      <span className="find"><Icon name="search" />
        <input type="search" name="q" value={text} onChange={(event) => setText(event.target.value)}
          placeholder={label} aria-label={label} autoFocus={autoFocus} />
      </span>
      {children}
      <span className="hidden" role="status">{found} found</span>
    </form>
  );
}

export default function List({ data, address }) {
  const { area, college, filters, view } = data;
  const query = useQuery(address);
  const change = useAddress();
  const navigate = useNavigate();
  const rest = change({ page: null }).split("?")[1];
  const cleared = Object.fromEntries(["q", "page", ...filters.map((f) => f.name)].map((name) => [name, null]));

  // The address answers at once; the data follows when the server has.
  const chosen = (filter) => {
    if (!query) return filter.chosen;
    const value = query.get(filter.name);
    return filter.choices.some(([choice]) => choice === value) ? value : "";
  };

  return (
    <>
      <div className="head">
        <h1>{area.many}</h1>
        <a className="button quiet" href={data.download + (rest ? `?${rest}` : "")}><Icon name="download" />Download CSV</a>
        {data.can_add && <Link className="button" to={`${area.to}new/${college ? `?college=${college.id}` : ""}`}><Icon name="plus" />Add {area.one_mid}</Link>}
      </div>
      <p className="facts"><span>{data.intro}</span></p>
      {college && <p className="scope">Showing <Link to={college.to}>{college.text}</Link> only <Link to={change({ college: null, page: null })}>Show every college</Link></p>}
      {data.views.length > 1 && (
        <nav className="views" aria-label="Views">
          {data.views.map(({ key, text }) => (
            <Link key={key} to={change({ view: key, page: null })} aria-current={key === view ? "true" : undefined}>{text}</Link>
          ))}
        </nav>
      )}
      <Find label={`Search ${area.many_mid}`} address={address} found={data.page.count}>
        {filters.map((f) => {
          const value = chosen(f);
          return (
            <select key={f.name} name={f.name} aria-label={f.label} className={value ? "set" : undefined} value={value}
              onChange={(event) => navigate(change({ [f.name]: event.target.value, page: null }), { replace: true })}>
              <option value="">{f.label}: any</option>
              {f.choices.map(([choice, text]) => <option key={choice} value={choice}>{text}</option>)}
            </select>
          );
        })}
        {data.filtering && <Link to={change(cleared)} replace>Clear</Link>}
      </Find>
      {data.table.rows.length > 0 ? <><Table table={data.table} /><Pages page={data.page} /></> : (
        <p className="empty">
          {data.filtering ? "Nothing matches this search. Try fewer words or clear the filters."
            : view !== "all" ? <>Nothing here right now. <Link to={change({ view: "all", page: null })}>See all {area.many_mid}</Link></>
              : `No ${area.many_mid} yet`}
        </p>
      )}
    </>
  );
}
