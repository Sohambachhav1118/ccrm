import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { readScreen, sendScreen, session } from "./api";
import { Notes } from "./parts";
import Shell from "./Shell";
import SignIn from "./SignIn";
import Activity from "./screens/Activity";
import College from "./screens/College";
import Detail from "./screens/Detail";
import Form from "./screens/Form";
import List from "./screens/List";
import PickCollege from "./screens/PickCollege";
import Report from "./screens/Report";
import Today from "./screens/Today";

// Django names the screen; this says which component draws it.
const SCREENS = {
  today: Today, list: List, college: College, detail: Detail, form: Form, pick: PickCollege,
  report: Report, activity: Activity,
};

const AppContext = createContext(null);
const NO_NOTES = { on: null, list: [] }; // notes belong to the address they were sent to

/** What every screen can use: { user, act, show, busy }.
 *  act(address, values) posts to a screen, then follows Django's answer: on to the next page with its notes,
 *  or back to the same form with the mistakes marked.
 */
export const useApp = () => useContext(AppContext);

export default function App() {
  const [me, setMe] = useState(null); // null until the session has been read
  const [failure, setFailure] = useState(null);
  const refresh = useCallback(() => session.read().then(setMe, setFailure), []);
  useEffect(() => { refresh(); }, [refresh]);

  const location = useLocation();
  if (failure) return <Trouble error={failure} alone />;
  if (!me) return null;
  if (!me.user) {
    if (location.pathname === "/sign-in/") return <SignIn sample={me.sample} demoAccounts={me.demo_accounts} onSignedIn={setMe} />;
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/sign-in/${next === "%2F" ? "" : `?next=${next}`}`} replace />;
  }
  if (location.pathname === "/sign-in/") return <Onward to={safeNext(location.search)} />;
  return <SignedIn user={me.user} refresh={refresh} signOut={() => session.end().then(() => window.location.assign("/sign-in/"))} />;
}

/** Only ever an address inside this app: "//elsewhere.com" and "https:" links are ignored. */
export function safeNext(search) {
  const next = new URLSearchParams(search).get("next") ?? "/";
  return /^\/(?![/\\])[^\t\r\n]*$/.test(next) ? next : "/";
}

/** Files come from Django, not from a screen, so a link to one opens Today and starts the download. */
function Onward({ to }) {
  const file = /\/(download|signed-copy)\/(\?|$)/.test(to);
  useEffect(() => { if (file) window.location.assign(to); }, [file, to]);
  return <Navigate to={file ? "/" : to} replace />;
}

function SignedIn({ user, refresh, signOut }) {
  const location = useLocation();
  const navigate = useNavigate();
  const address = location.pathname + location.search;
  const [shown, setShown] = useState({ address: null, data: null, error: null });
  const [again, setAgain] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState(NO_NOTES);
  const main = useRef(null);
  const back = useNavigationType() === "POP"; // the browser puts the scroll back itself
  const here = useRef(address); // where the person is now, for answers that arrive late
  useEffect(() => { here.current = address; }, [address]);

  const failed = useCallback((error) => {
    if (error.name === "AbortError") return;
    if (error.status === 401) refresh();
    else setShown({ address, data: null, error });
  }, [address, refresh]);

  // The old screen stays up until the new one has arrived, and a slow answer to an old click is dropped.
  useEffect(() => {
    const stop = new AbortController();
    readScreen(address, stop.signal).then((data) => setShown({ address, data, error: null }), failed);
    return () => stop.abort();
  }, [address, again, failed]);

  const title = shown.error ? "Not shown" : shown.data?.title;
  useEffect(() => { if (title) document.title = `${title} · CCRM`; }, [title]);

  // A new page starts at the top, and a screen reader is told about it. Changing a filter is not a new page.
  const page = shown.address?.split("?")[0];
  const first = useRef(true);
  useEffect(() => {
    if (!page) return;
    if (first.current) { first.current = false; return; }
    if (window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
    else if (!back) window.scrollTo(0, 0);
    // Not away from a box that has already taken the focus, such as a search.
    if (!main.current.contains(document.activeElement)) main.current.focus({ preventScroll: true });
  }, [page, shown.data?.screen]);

  const act = useCallback(async (target, values) => {
    setBusy(true);
    try {
      const answer = await sendScreen(target, values);
      if (here.current !== address) {
        // They moved on while it was saving. Leave them there, but say how it went.
        const lost = [{ text: `“${answer.title}” was not saved. Open it again to finish it.`, tone: "error" }];
        setNotes({ on: here.current, list: answer.go ? answer.notes : lost });
      } else if (answer.go) {
        setNotes({ on: answer.go, list: answer.notes });
        if (answer.go === address) {
          setAgain((n) => n + 1);
          window.scrollTo(0, 0);
          main.current?.focus({ preventScroll: true });
        }
        else navigate(answer.go);
      } else {
        setNotes(NO_NOTES);
        setShown({ address, data: answer, error: null });
        window.scrollTo(0, 0);
      }
    } catch (error) {
      if (error.status === 401) refresh();
      else {
        setNotes({ on: here.current, list: [{ text: error.message, tone: "error" }] });
        window.scrollTo(0, 0);
      }
    } finally {
      setBusy(false);
    }
  }, [address, navigate, refresh]);

  useEffect(() => setNotes((now) => (now.on === shown.address ? now : NO_NOTES)), [shown.address]);

  const leave = () => signOut().catch((error) => setNotes({ on: here.current, list: [{ text: error.message, tone: "error" }] }));

  const app = useMemo(() => ({ user, act, busy }), [user, act, busy]);
  const Screen = SCREENS[shown.data?.screen];
  return (
    <AppContext.Provider value={app}>
      <div className="app">
        <Shell user={user} signOut={leave} />
        <main id="main" ref={main} tabIndex={-1} aria-busy={shown.address !== address}>
          <Notes notes={notes.on === shown.address ? notes.list : []} />
          {shown.error ? <Trouble error={shown.error} /> : Screen && <Screen key={page} data={shown.data} address={shown.address} />}
        </main>
      </div>
    </AppContext.Provider>
  );
}

function Trouble({ error, alone }) {
  const heading = error.status === 403 || error.status === 404 ? error.message : "This page could not be shown";
  const text = {
    403: "Ask an administrator if you need to view or change this kind of record.",
    404: "The record may have been removed, or the link may be incomplete.",
  }[error.status] ?? error.message;
  return (
    <div className={alone ? "alone" : "narrow"}>
      <h1>{heading}</h1>
      <p className="facts"><span>{text}</span></p>
      <p className="scope"><a href="/">Go to Today</a></p>
    </div>
  );
}
