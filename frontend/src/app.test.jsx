import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App, { safeNext, useApp } from "./app";

// Stands in for every screen, so these tests are only about the base.
vi.mock("./screens/Today", () => ({
  default: function Stub({ data }) {
    const { act } = useApp();
    return <><h1>{data.title}</h1><button onClick={() => act("/act/", {})}>Act</button></>;
  },
}));

const SIGNED_OUT = { user: null, sample: { planner: { months: [], today_left: 50 }, colleges: [] }, demo_accounts: ["manager"] };
const link = (text) => ({ to: `/${text.toLowerCase()}/`, text, icon: "x" });
const SIGNED_IN = {
  user: { name: "Asha Rao", role: "Manager", menu: [{ title: "Partners", items: [link("Colleges"), link("MoUs"), link("Slow")] }] },
};
const page = (title) => [200, { screen: "today", title }];
const heading = (name) => screen.findByRole("heading", { level: 1, name });
const go = (name) => fireEvent.click(screen.getByRole("link", { name }));
const here = () => window.location.pathname + window.location.search;
const settled = () => new Promise((done) => setTimeout(done, 20)); // long enough for a wrong answer to show

let replies; // "METHOD /address" -> [status, data], or a function given the request's options

// Like the real fetch, it stops when asked to.
const stopped = (signal) => new Promise((_, reject) => signal.addEventListener("abort", () => reject(new DOMException("Stopped", "AbortError"))));

beforeEach(() => {
  replies = { "GET /api/session/": [200, SIGNED_OUT] };
  window.scrollTo = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (address, options = {}) => {
    const reply = replies[`${options.method ?? "GET"} ${address}`] ?? [404, { detail: "There is nothing at this address" }];
    if (typeof reply === "function") return reply(options);
    return { ok: reply[0] < 400, status: reply[0], json: async () => reply[1] };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const open = (address) => {
  window.history.replaceState(null, "", address);
  render(<BrowserRouter><App /></BrowserRouter>);
};
const openSignedIn = (address) => { replies["GET /api/session/"] = [200, SIGNED_IN]; open(address); };
const signIn = () => {
  fireEvent.change(screen.getByLabelText("Username"), { target: { value: "manager" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a password" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
};

it("sends a visitor to sign in, then on to the page they asked for", async () => {
  replies["POST /api/session/"] = [200, SIGNED_IN];
  replies["GET /api/screens/mous/?view=expiring"] = page("MoUs");
  open("/mous/?view=expiring");
  await screen.findByLabelText("Username");
  expect(here()).toBe("/sign-in/?next=%2Fmous%2F%3Fview%3Dexpiring");
  signIn();
  await heading("MoUs");
  expect(here()).toBe("/mous/?view=expiring");
  expect(screen.getByRole("link", { name: "MoUs" }).getAttribute("aria-current")).toBe("page");
});

it.each([[400, "No match"], [429, "Too many tries"]])("says why signing in failed (%i) and keeps the username", async (status, detail) => {
  replies["POST /api/session/"] = [status, { detail }];
  open("/sign-in/");
  await screen.findByLabelText("Username");
  signIn();
  expect((await screen.findByRole("alert")).textContent).toBe(detail);
  expect(screen.getByLabelText("Username").value).toBe("manager");
  expect(screen.getByLabelText("Password").value).toBe("");
  expect(document.activeElement).toBe(screen.getByLabelText("Password"));
  expect(screen.getByRole("button", { name: "Sign in" }).disabled).toBe(false);
});

it.each([["manager", "manager"], ["admin", ""]])("?as=%s fills in %j", async (name, filled) => {
  open(`/sign-in/?as=${name}`);
  expect((await screen.findByLabelText("Username")).value).toBe(filled);
  expect(document.activeElement.id).toBe(filled ? "id_password" : "id_username");
});

it("only goes on to addresses inside the app", () => {
  const next = (address) => safeNext(`?next=${encodeURIComponent(address)}`);
  for (const address of ["//evil.com", "https://evil.com", "/\\evil.com"]) expect(next(address)).toBe("/");
  expect(next("/mous/?view=expiring")).toBe("/mous/?view=expiring");
  expect(safeNext("")).toBe("/");
});

// The router cannot read such an address, and the page would be blank.
it("refuses an address hidden behind a tab", () => {
  expect(safeNext("?next=%2F%09%2Fevil.com")).toBe("/");
});

it("returns to sign-in when the session ends part way through", async () => {
  replies["GET /api/screens/"] = page("Today");
  replies["GET /api/screens/colleges/"] = [401, { detail: "Sign in first." }];
  openSignedIn("/");
  await heading("Today");
  replies["GET /api/session/"] = [200, SIGNED_OUT];
  go("Colleges");
  await screen.findByLabelText("Username");
  expect(here()).toBe("/sign-in/?next=%2Fcolleges%2F");
});

it("shows why a page is refused", async () => {
  replies["GET /api/screens/activity/"] = [403, { detail: "Your role does not allow this" }];
  openSignedIn("/activity/");
  await heading("Your role does not allow this");
});

it("drops a slow answer to an old address", async () => {
  let signal;
  replies["GET /api/screens/"] = page("Today");
  replies["GET /api/screens/slow/"] = (options) => stopped(signal = options.signal);
  replies["GET /api/screens/colleges/"] = page("Colleges");
  openSignedIn("/");
  await heading("Today");
  go("Slow");
  await waitFor(() => expect(signal).toBeDefined());
  go("Colleges");
  await heading("Colleges");
  expect(signal.aborted).toBe(true);
});

const saved = [200, { go: "/mous/", notes: [{ text: "Saved", tone: "success" }] }];

it("shows a note on the page it arrives with, after an earlier move", async () => {
  Object.assign(replies, {
    "GET /api/screens/": page("Today"), "GET /api/screens/colleges/": page("Colleges"),
    "GET /api/screens/mous/": page("MoUs"), "POST /api/screens/act/": saved,
  });
  openSignedIn("/");
  await heading("Today");
  go("Colleges");
  await heading("Colleges");
  fireEvent.click(screen.getByRole("button", { name: "Act" }));
  await heading("MoUs");
  await settled();
  expect(screen.queryByText("Saved")).not.toBeNull();
});

it("clears the first page's note on leaving it", async () => {
  Object.assign(replies, {
    "GET /api/screens/mous/": page("MoUs"), "GET /api/screens/colleges/": page("Colleges"), "POST /api/screens/act/": saved,
  });
  openSignedIn("/mous/");
  await heading("MoUs");
  fireEvent.click(screen.getByRole("button", { name: "Act" }));
  await screen.findByText("Saved");
  go("Colleges");
  await heading("Colleges");
  await settled();
  expect(screen.queryByText("Saved")).toBeNull();
});

it("keeps the page up when an old answer is stopped half way", async () => {
  const reading = vi.fn(stopped);
  replies["GET /api/screens/"] = page("Today");
  replies["GET /api/screens/slow/"] = ({ signal }) => ({ ok: true, status: 200, json: () => reading(signal) });
  replies["GET /api/screens/colleges/"] = () => new Promise(() => {});
  openSignedIn("/");
  await heading("Today");
  go("Slow");
  await waitFor(() => expect(reading).toHaveBeenCalled());
  go("Colleges");
  await settled();
  expect(screen.queryByRole("heading", { level: 1, name: "Today" })).not.toBeNull();
});

it("does not bring back a form after the person has moved on", async () => {
  let answer;
  Object.assign(replies, {
    "GET /api/screens/": page("Today"), "GET /api/screens/colleges/": page("Colleges"),
    "POST /api/screens/act/": () => new Promise((resolve) => { answer = resolve; }),
  });
  openSignedIn("/");
  await heading("Today");
  fireEvent.click(screen.getByRole("button", { name: "Act" }));
  await waitFor(() => expect(answer).toBeDefined());
  go("Colleges");
  await heading("Colleges");
  answer({ ok: false, status: 422, json: async () => ({ screen: "today", title: "Old form" }) });
  await settled();
  expect(screen.queryByRole("heading", { name: "Old form" })).toBeNull();
});
