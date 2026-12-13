import { Link } from "react-router-dom";
import { useApp } from "../app";
import { Crumbs, Details, History, Value } from "../parts";

export default function Detail({ data }) {
  const { area, can_change: canChange, guests, history } = data;
  return (
    <>
      <Crumbs items={[{ text: area.many, to: area.to }, data.college]} />
      <div className="head"><h1>{data.title}</h1>{canChange && <Link className="button quiet" to={`${area.to}${data.id}/edit/`}>Edit</Link>}</div>
      {data.status && <p className="facts"><Value value={data.status} /></p>}
      {data.can_finish && <Finish id={data.id} />}
      <Details items={data.details} />
      {guests && <Guests event={data.id} guests={guests} canChange={canChange} />}
      {history && (
        <section><h2>History</h2>
          {history.length > 0 ? <History entries={history} /> : <p className="none">No changes since the data was loaded</p>}
        </section>
      )}
    </>
  );
}

function Finish({ id }) {
  const { act, busy } = useApp();
  const finish = (event) => {
    event.preventDefault();
    act(`/followups/${id}/complete/`, { outcome: event.currentTarget.elements.outcome.value });
  };
  return (
    <form className="finish" onSubmit={finish}>
      <label htmlFor="outcome">What came of it?</label>
      <textarea id="outcome" name="outcome" rows="3" required />
      <button className="button" disabled={busy}>Mark done</button>
    </form>
  );
}

function Guests({ event, guests, canChange }) {
  const { act, busy } = useApp();
  const remove = (submit, guest) => {
    submit.preventDefault();
    act(`/taking-part/${event}/${guest.id}/remove/`);
  };
  return (
    <section><div className="subhead"><h2>Colleges taking part</h2>{canChange && <Link to={guests.add}>Add a college</Link>}</div>
      <div className="scroll"><table className="guests">
        <thead><tr>
          <th scope="col">College</th><th scope="col" className="num">Registered</th><th scope="col" className="num">Attended</th>
          {canChange && <th scope="col"><span className="hidden">Actions</span></th>}
        </tr></thead>
        <tbody>
          <tr>
            <th scope="row"><Link to={guests.host.to}>{guests.host.text}</Link> <span className="none">Host</span></th>
            <td className="num">{guests.host.registered}</td><td className="num">{guests.host.attended}</td>
            {canChange && <td />}
          </tr>
          {guests.rows.map((guest) => (
            <tr key={guest.id}>
              <th scope="row"><Link to={guest.to}>{guest.text}</Link></th>
              <td className="num">{guest.registered}</td><td className="num">{guest.attended}</td>
              {canChange && (
                <td className="acts">
                  <Link to={guest.edit} aria-label={`Edit ${guest.text}`}>Edit</Link>
                  <form onSubmit={(submit) => remove(submit, guest)}>
                    <button className="text" aria-label={`Remove ${guest.text}`} disabled={busy}>Remove</button>
                  </form>
                </td>
              )}
            </tr>
          ))}
          {guests.rows.length > 0 && (
            <tr className="total-row">
              <th scope="row">Total</th><td className="num">{guests.registered}</td><td className="num">{guests.attended}</td>
              {canChange && <td />}
            </tr>
          )}
        </tbody>
      </table></div>
    </section>
  );
}
