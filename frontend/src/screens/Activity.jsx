import { Link } from "react-router-dom";
import { History, Pages } from "../parts";
import { Find } from "./List";

export default function Activity({ data, address }) {
  const { q, entries, page } = data;
  return (
    <>
      <div className="head"><h1>Activity log</h1></div>
      <p className="facts"><span>Every record added, changed or deleted, and who did it</span></p>
      <Find label="Record or person" address={address} found={page.count}>
        {q && <Link to="/activity/" replace>Clear</Link>}
      </Find>
      {entries.length > 0
        ? <><History entries={entries} named /><Pages page={page} /></>
        : <p className="empty">{q ? "Nothing matches this search" : "No changes recorded yet"}</p>}
    </>
  );
}
