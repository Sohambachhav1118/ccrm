import { Link } from "react-router-dom";
import { Icon, Lane, Legend, Months, plural } from "../parts";

export default function Today({ data }) {
  const { planner, months } = data;
  const since = months[0];
  return (
    <>
      <div className="head">
        <h1>{data.date} <span>{data.weekday}</span></h1>
        <nav className="switch" aria-label="Whose work">
          <Link to="/" aria-current={data.mine ? undefined : "true"}>Everyone</Link>
          <Link to="/?who=me" aria-current={data.mine ? "true" : undefined}>Mine</Link>
        </nav>
        {data.can_plan && <Link className="button" to="/followups/new/"><Icon name="plus" />Add follow-up</Link>}
      </div>

      <ul className="figures">
        <li className={data.overdue_count ? "alert" : undefined}>
          <Link to="/followups/?view=overdue"><b>{data.overdue_count}</b>{plural(data.overdue_count, "follow-up")} overdue</Link>
        </li>
        <li><Link to="/enquiries/"><b>{data.enquiry_count}</b>open {plural(data.enquiry_count, "enquiry", "enquiries")}</Link></li>
        <li><Link to="/mous/?view=expiring"><b>{data.mou_count}</b>{plural(data.mou_count, "MoU")} ending within 90 days</Link></li>
        <li><a href="#events"><b>{data.event_count}</b>{plural(data.event_count, "event")} in the next 30 days</a></li>
      </ul>

      <section className="planner">
        <div className="subhead">
          <h2>Partner year</h2><span>Weakest first, {planner.start} to {planner.last}</span>
          <Link to="/colleges/?view=partners">All {data.partner_count} {plural(data.partner_count, "partner")}</Link>
        </div>
        {data.care.length > 0 ? (
          <>
            <div className="row top"><span /><span title="Relationship pulse, out of 100">Pulse</span><Months planner={planner} /><span /></div>
            <ol>{data.care.map((college) => <CareRow key={college.id} college={college} planner={planner} />)}</ol>
            <Legend />
          </>
        ) : <p className="none">No partner colleges to score yet</p>}
      </section>

      <div className="pair">
        <div>
          <section>
            <div className="subhead"><h2>Follow-ups due</h2><Link to="/followups/?view=week">Next 7 days</Link></div>
            <Rows rows={data.followups} empty="Nothing due in the next 7 days" />
          </section>
          <section id="events">
            <div className="subhead"><h2>Coming up on campus</h2><span>Next 30 days</span></div>
            <Rows rows={data.events} empty="No events or workshops scheduled" />
          </section>
        </div>
        <div>
          <section>
            <div className="subhead"><h2>Open enquiries</h2><Link to="/enquiries/">All {data.enquiry_count}</Link></div>
            <Rows short rows={data.enquiries} empty="Every enquiry is closed" />
          </section>
          <section>
            <div className="subhead"><h2>MoUs ending soon</h2><Link to="/mous/?view=expiring">All {data.mou_count}</Link></div>
            <Rows short rows={data.mous} empty="No agreement ends soon" />
          </section>
          <section>
            <div className="subhead"><h2>Students taking part</h2><span>Last 12 months</span></div>
            <p className="total"><b>{data.student_total.toLocaleString("en")}</b> in programmes started since {since.full}</p>
            <ol className="bars">
              {months.map((m, n) => (
                <li key={m.month} tabIndex={0} aria-label={`${m.full}: ${m.total} students`}>
                  <span className="tip" aria-hidden="true">{m.month}: {m.total}</span>
                  <i aria-hidden="true" style={{ height: `${m.height}%` }} className={n === months.length - 1 ? "current" : undefined} />
                </li>
              ))}
            </ol>
            <p className="axis" aria-hidden="true"><span>{since.month}</span><span>This month</span></p>
          </section>
        </div>
      </div>
    </>
  );
}

const CareRow = ({ college, planner }) => (
  <li className="row">
    <p className="who"><Link to={college.to}>{college.name}</Link><span>{college.reason}</span></p>
    <b className={`score${college.low ? " low" : ""}`} aria-label={`Pulse ${college.score} of 100`}>{college.score}</b>
    <Lane planner={planner} lane={college.lane} />
    <p className="next">
      {college.step ? <Link to={college.step.to}>{college.step.text}</Link> : college.planned && <span>Next step planned</span>}
    </p>
  </li>
);

/** The short rows have no date in front. */
const Rows = ({ rows, empty, short }) => (
  <ul className={`rows${short ? " short" : ""}`}>
    {rows.map((row) => (
      <li key={row.id}>
        {!short && <time dateTime={row.on} className={row.late ? "late" : undefined}>{row.when}</time>}
        <p><Link to={row.to}>{row.text}</Link><span>{row.college}</span></p>
        <span className="by">{row.by}</span>
      </li>
    ))}
    {rows.length === 0 && <li className="none">{empty}</li>}
  </ul>
);
