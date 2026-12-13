import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { session } from "./api";
import campus from "./campus.svg?raw";
import { Lane, Mark, Months, useAddress } from "./parts";

// One object for good: a new one on each render would redraw the scene and restart its lights.
const SCENE = { __html: campus };

export default function SignIn({ sample, demoAccounts, onSignedIn }) {
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState(false);
  const username = useRef(null);
  const password = useRef(null);
  const { key, search } = useLocation();
  const address = useAddress();

  useEffect(() => { document.title = "Sign in · CCRM"; }, []);

  // Keyed on the visit, so that choosing the same name twice fills it in again.
  useEffect(() => {
    const chosen = new URLSearchParams(search).get("as");
    if (!demoAccounts.includes(chosen)) return;
    username.current.value = chosen;
    password.current.focus();
  }, [key, search, demoAccounts]);

  const submit = async (event) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setError("");
    setWaiting(true);
    try {
      onSignedIn(await session.start(values));
    } catch (refused) {
      setError(refused.message);
      setWaiting(false);
      password.current.value = "";
      password.current.focus();
    }
  };

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <main id="main">
        <div className="door">
          <div className="signin">
            <p className="brand"><Mark />CCRM</p>
            <div>
              <h1>See which colleges have gone quiet</h1>
              <p>MoUs, visits, workshops and promises to every partner college, on one year planner</p>
              <form method="post" onSubmit={submit}>
                {error && <p className="note error" role="alert">{error}</p>}
                <label htmlFor="id_username">Username</label>
                <input ref={username} id="id_username" name="username" autoComplete="username" autoCapitalize="none" maxLength={150} required autoFocus />
                <label htmlFor="id_password">Password</label>
                <input ref={password} id="id_password" name="password" type="password" autoComplete="current-password" required />
                <button className="button" disabled={waiting}>Sign in</button>
              </form>
              {demoAccounts.length > 0 && (
                <p className="demo">Demo: {demoAccounts.map((name) => (
                  <Link key={name} to={address({ as: name })} replace>{name[0].toUpperCase() + name.slice(1)}</Link>
                ))}</p>
              )}
            </div>
          </div>
          <figure className="sample" role="img" aria-label="Three example campuses at dusk. Two have their lights on and regular contact on the year planner below. The third, Deccan Lakeside, is dark: nobody has been in touch for 169 days and its MoU has ended.">
            <div style={{ display: "contents" }} dangerouslySetInnerHTML={SCENE} />
            <ul className="names" aria-hidden="true">{sample.colleges.map(({ name, said }) => <li key={name}>{name}<span>{said}</span></li>)}</ul>
            <div className="planner solo" aria-hidden="true">
              <div className="row top"><span /><Months planner={sample.planner} /></div>
              <ol>{sample.colleges.map(({ name, lane }) => (
                <li key={name} className="row"><p className="who">{name}</p><Lane planner={sample.planner} lane={lane} quiet /></li>
              ))}</ol>
            </div>
          </figure>
        </div>
      </main>
    </>
  );
}
