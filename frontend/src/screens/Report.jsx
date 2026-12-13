import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { Icon, useAddress } from "../parts";

export default function Report({ data }) {
  const { start, end, tables, errors } = data;
  const address = useAddress();
  const navigate = useNavigate();
  const form = useRef(null);
  // The boxes follow the address, so Back shows the dates the tables are for.
  useEffect(() => {
    form.current.elements.start.value = start;
    form.current.elements.end.value = end;
  }, [start, end]);

  const apply = (event) => {
    event.preventDefault();
    navigate(address(Object.fromEntries(new FormData(event.currentTarget))));
  };
  return (
    <>
      <div className="head"><h1>Reports</h1>
        {tables.length > 0 && <a className="button quiet" href={`${data.download}?${new URLSearchParams({ start, end })}`}><Icon name="download" />Download CSV</a>}
      </div>
      <p className="facts"><span>How partnerships, programmes and the team are doing</span></p>
      <form className="filters period" ref={form} onSubmit={apply}>
        <label htmlFor="id_start">From</label><input type="date" name="start" id="id_start" required />
        <label htmlFor="id_end">To</label><input type="date" name="end" id="id_end" required />
        <button className="button quiet">Apply</button>
      </form>
      {errors.length > 0 && <p className="note error" role="alert">{errors.join(" ")}</p>}
      <div className="reports">{tables.map((table) => <Summary key={table.title} table={table} />)}</div>
    </>
  );
}

const Summary = ({ table: { title, note, headings, rows } }) => (
  <section className={headings.length > 2 ? "wide" : undefined}><div className="subhead"><h2>{title}</h2><span>{note}</span></div>
    {rows.length > 0 ? (
      <div className="scroll"><table>
        <thead><tr>{headings.map((heading, n) => <th key={heading} scope="col" className={n ? "num" : undefined}>{heading}</th>)}</tr></thead>
        <tbody>{rows.map(([name, ...figures], n) => (
          <tr key={n} className={name === "Total" ? "total-row" : undefined}>
            <th scope="row">{name}</th>
            {figures.map((figure, i) => <td key={i} className="num">{figure.toLocaleString("en-GB")}</td>)}
          </tr>
        ))}</tbody>
      </table></div>
    ) : <p className="none">Nothing in this period</p>}
  </section>
);
