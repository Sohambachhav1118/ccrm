import { Link } from "react-router-dom";
import { Badge, Crumbs, Details, History, Icon, Lane, Legend, Months, Table } from "../parts";

export default function College({ data }) {
  const { planner, pulse, sections } = data;
  return (
    <>
      <Crumbs items={[{ to: data.area.to, text: data.area.many }]} />
      <div className="head">
        <h1>{data.title}</h1>
        {data.can_change && <Link className="button quiet" to={`/colleges/${data.id}/edit/`}>Edit</Link>}
        {data.can_plan && <Link className="button" to={`/followups/new/?college=${data.id}`}><Icon name="plus" />Add follow-up</Link>}
      </div>
      <p className="facts"><Badge value={data.stage} />{data.facts.map((fact) => <span key={fact}>{fact}</span>)}</p>

      <section className="planner solo">
        <div className="subhead"><h2>Year planner</h2><span>{planner.start} to {planner.last}</span></div>
        <div className="row top"><span /><Months planner={planner} /></div>
        <ol>{data.tracks.map((track) => (
          <li key={track.text} className="row"><p className="who">{track.text}</p><Lane planner={planner} lane={track.lane} solo /></li>
        ))}</ol>
        <Legend />
      </section>

      {pulse ? <Vital pulse={pulse} /> : <p className="scope">Pulse scores start once a college becomes a partner</p>}

      <nav className="views" aria-label="On this page">
        {sections.map(({ area, count }) => <a key={area.slug} href={`#${area.slug}`}>{area.many} <span>{count}</span></a>)}
      </nav>
      {sections.map(({ area, count, can_add, table }) => (
        <section key={area.slug} id={area.slug}>
          <div className="subhead">
            <h2>{area.many}</h2>
            {count > 5 && <Link to={`${area.to}?view=all&college=${data.id}`}>See all {count}</Link>}
            {can_add && <Link to={`${area.to}new/?college=${data.id}`}>Add {area.one_mid}</Link>}
          </div>
          {table.rows.length > 0 ? <Table table={table} /> : <p className="none">None recorded</p>}
        </section>
      ))}
      <section><h2>About the college</h2><Details items={data.details} /></section>
      {data.history && (
        <section>
          <h2>History</h2>
          {data.history.length > 0 ? <History entries={data.history} /> : <p className="none">No changes since the data was loaded</p>}
        </section>
      )}
    </>
  );
}

const Vital = ({ pulse }) => (
  <section className="vital">
    <div className="score">
      <h2>Relationship pulse</h2>
      <p className="big"><b>{pulse.score}</b><span>of 100</span></p>
      <Badge value={pulse.band} />
    </div>
    <ol>{pulse.factors.map((f) => (
      <li key={f.label}>
        <p className="who">{f.label}<span>{f.reason}</span></p>
        <span className="points"><b>{f.points}</b> of {f.max}</span>
        <span className="meter" aria-hidden="true"><u style={{ width: `${Math.round((100 * f.points) / f.max)}%` }} /></span>
        <p className="next">{f.step ? <Link to={f.step.to}>{f.step.text}</Link> : f.planned && <span>Already planned</span>}</p>
      </li>
    ))}</ol>
  </section>
);
