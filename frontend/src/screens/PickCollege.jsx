import { Link } from "react-router-dom";
import { Crumbs, Pages, useAddress } from "../parts";
import { Find } from "./List";

/** The first step of adding anything. The form opens at this same address once it names a college. */
export default function PickCollege({ data, address }) {
  const change = useAddress();
  return (
    <div className="narrow">
      <Crumbs items={data.crumbs} />
      <h1>{data.question}</h1>
      <Find label="Name, code or city" address={address} found={data.page.count} autoFocus />
      {data.colleges.length > 0 ? (
        <>
          <ul className="rows picks">
            {data.colleges.map((c) => (
              <li key={c.id}><Link to={change({ college: c.id, q: null, page: null })}>{c.name}<span>{c.city}</span></Link></li>
            ))}
          </ul>
          <Pages page={data.page} />
        </>
      ) : (
        <p className="empty">
          No {data.joining && "other "}college matches.{" "}
          {data.joining ? "Colleges already taking part are not listed here."
            : data.can_add_college ? <><Link to="/colleges/new/">Add a college</Link> first.</>
              : "Ask a manager to add it."}
        </p>
      )}
    </div>
  );
}
