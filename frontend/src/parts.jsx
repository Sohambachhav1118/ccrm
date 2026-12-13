// Pieces used by more than one screen. Class names match crm/static/crm/app.css.
import { Link, useLocation } from "react-router-dom";

const icons = () => document.getElementById("root")?.dataset.icons ?? "";

export const Icon = ({ name }) => <svg className="icon" aria-hidden="true"><use href={`${icons()}#${name}`} /></svg>;

export const Mark = () => (
  <svg className="mark" viewBox="0 0 20 20" aria-hidden="true">
    <path d="M1 6h9M1 14h16" stroke="currentColor" strokeWidth="3" /><path className="now" d="M13 1v18" strokeWidth="2" />
  </svg>
);

export const plural = (count, one, many = `${one}s`) => (count === 1 ? one : many);

export const Notes = ({ notes }) => (
  <div className="notes" role="status">
    {notes.map((note) => <p key={note.text} className={`note ${note.tone}`}>{note.text}</p>)}
  </div>
);

export const Badge = ({ value }) => <span className={`badge ${value.tone}`}>{value.text}</span>;

/** One field as Django described it: see crm/show.py, cell(). */
export function Value({ value }) {
  if ("pulse" in value) return <Strip pulse={value.pulse} />;
  if (value.tone) return <Badge value={value} />;
  if (value.empty) return <span className="none">{value.text}</span>;
  if (value.to) return <Link to={value.to}>{value.text}</Link>;
  if (value.href) return <a href={value.href} {...(value.outside ? { target: "_blank", rel: "noopener noreferrer" } : {})}>{value.text}</a>;
  return <span className="lines">{value.text}</span>;
}

/** The five-part pulse bar. Each part is as wide as the points it can earn. */
export const Strip = ({ pulse }) =>
  pulse ? (
    <span className="pulse" role="img" aria-label={`Pulse ${pulse.score} out of 100, ${pulse.band}`}>
      <b>{pulse.score}</b>
      <span className="strip">
        {pulse.factors.map((f) => <i key={f.title} className={`w${f.max}`} title={f.title}><u style={{ width: `${f.fill}%` }} /></i>)}
      </span>
    </span>
  ) : <span className="none">Not scored</span>;

export const Table = ({ table }) => (
  <div className="scroll"><table>
    <thead><tr>{table.columns.map((c) => <th key={c.text} scope="col" className={c.figure ? "num" : undefined}>{c.text}</th>)}</tr></thead>
    <tbody>
      {table.rows.map((row) => (
        <tr key={row.id}>
          {row.cells.map((cell, n) => {
            const { under, note, ...value } = cell;
            return n === 0 ? (
              <th key={n} scope="row"><Link to={row.to}>{value.text}</Link>{under && <span className="host">{under}</span>}</th>
            ) : (
              <td key={n} className={table.columns[n].figure ? "num" : undefined}><Value value={value} />{note && <span className="none"> {note}</span>}</td>
            );
          })}
        </tr>
      ))}
    </tbody>
  </table></div>
);

/** This address with some of its query changed. A null removes that part. */
export function useAddress() {
  const { pathname, search } = useLocation();
  return (changes) => {
    const query = new URLSearchParams(search);
    Object.entries(changes).forEach(([name, value]) => (value === null || value === "" ? query.delete(name) : query.set(name, value)));
    const text = query.toString();
    return pathname + (text && `?${text}`);
  };
}

export function Pages({ page }) {
  const address = useAddress();
  return (
    <nav className="pages" aria-label="Pages">
      <span>{page.count > 0 && `${page.from} to ${page.to} of ${page.count}`}</span>
      {page.number > 1 && <Link to={address({ page: page.number - 1 })}>Previous</Link>}
      {page.number < page.pages && <Link to={address({ page: page.number + 1 })}>Next</Link>}
    </nav>
  );
}

export const Crumbs = ({ items }) => <p className="crumb">{items.map((item) => <Link key={item.to} to={item.to}>{item.text}</Link>)}</p>;

export const Details = ({ items }) => (
  <dl className="details">{items.map((item) => <div key={item.label}><dt>{item.label}</dt><dd><Value value={item.value} /></dd></div>)}</dl>
);

/** Changes to one record, or to everything when `named`. */
export const History = ({ entries, named }) => (
  <ol className="history">
    {entries.map((entry) => (
      <li key={entry.id}><time>{entry.at}</time><div>
        <p>{entry.actor} <span>{entry.action}{named ? "" : " this"}</span>{named && ` ${entry.label}`}</p>
        {entry.changes.length > 0 && <dl>{entry.changes.map((c) => (
          <div key={c.name}><dt>{c.name}</dt><dd><del>{c.before}</del> <span>to</span> <ins>{c.after}</ins></dd></div>
        ))}</dl>}
      </div></li>
    ))}
  </ol>
);

/** One row of the year planner. Positions come from Django, so every screen agrees on the dates. */
export const Lane = ({ planner, lane, solo, quiet }) => (
  <div className={`lane${solo ? " solo" : ""}`} {...(quiet ? {} : { role: "img", "aria-label": lane.summary })}>
    {planner.months.map((m) => <i key={m.text} className="month" style={{ left: `${m.left}%` }} />)}
    {lane.spans.map((s, n) => (
      <i key={n} className={`span${s.over ? " over" : ""}${s.ends ? " ends" : ""}`} style={{ left: `${s.left}%`, width: `${s.width}%` }} title={s.text || undefined} />
    ))}
    {lane.quiet && <i className="quiet" style={{ left: `${lane.quiet.left}%`, width: `${lane.quiet.width}%` }}><b>{lane.quiet.text}</b></i>}
    <i className="now" style={{ left: `${planner.today_left}%` }} />
    {lane.marks.map((m, n) => <i key={n} className={`dot ${m.kind}`} style={{ left: `${m.left}%` }} title={m.text || undefined} />)}
  </div>
);

export const Months = ({ planner }) => (
  <div className="lane head" aria-hidden="true">
    {planner.months.map((m) => <span key={m.text} style={{ left: `${m.left}%` }}><b className={m.now ? "covered" : undefined}>{m.text}</b></span>)}
    <em style={{ left: `${planner.today_left}%` }}>Today</em>
  </div>
);

export const Legend = () => (
  <ul className="legend" aria-label="Key">
    <li><i className="dot contact" />Contact</li><li><i className="dot event" />Event or workshop</li><li><i className="dot planned" />Planned</li>
    <li><i className="dot late" />Overdue</li><li><i className="span" />MoU in force</li>
  </ul>
);
