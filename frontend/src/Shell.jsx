import { Link, useLocation, useNavigate } from "react-router-dom";
import { Icon, Mark } from "./parts";

export default function Shell({ user, signOut }) {
  const { pathname } = useLocation();
  const navigate = useNavigate();

  const find = (event) => {
    event.preventDefault();
    navigate(`/colleges/?${new URLSearchParams(new FormData(event.currentTarget))}`);
    event.currentTarget.reset();
  };
  // A record or form inside an area still belongs to that area's item.
  const current = (here) => (here ? "page" : undefined);

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="side">
        <Link className="brand" to="/"><Mark />CCRM</Link>
        <form className="find" action="/colleges/" role="search" onSubmit={find}>
          <Icon name="search" /><input type="search" name="q" placeholder="Find a college" aria-label="Find a college" />
        </form>
        <nav aria-label="Main">
          <Link to="/" aria-current={current(pathname === "/")}><Icon name="calendar-days" />Today</Link>
          {user.menu.map(({ title, items }) => [
            <h2 key={title}>{title}</h2>,
            ...items.map(({ to, href, text, icon }) => (to
              ? <Link key={to} to={to} aria-current={current(pathname.startsWith(to))}><Icon name={icon} />{text}</Link>
              : <a key={href} href={href}><Icon name={icon} />{text}</a>)),
          ])}
        </nav>
        <div className="me">
          <p><strong>{user.name}</strong><span>{user.role}</span></p>
          <button type="button" aria-label="Sign out" title="Sign out" onClick={signOut}><Icon name="log-out" /></button>
        </div>
      </header>
    </>
  );
}
