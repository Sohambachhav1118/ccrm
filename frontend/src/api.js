// The one place that talks to Django. The session is a cookie the browser keeps; no password or token is stored here.

const cookie = (name) =>
  document.cookie.split("; ").find((part) => part.startsWith(`${name}=`))?.slice(name.length + 1) ?? "";

export class Refused extends Error {
  constructor(status, data) {
    super(data.detail ?? "Something went wrong on our side. Nothing from your last action was saved. Try it again.");
    this.status = status;
    this.data = data;
  }
}

async function call(address, options = {}) {
  let response;
  try {
    response = await fetch(address, {
      credentials: "same-origin",
      ...options,
      headers: { Accept: "application/json", ...(options.method ? { "X-CSRFToken": cookie("csrftoken") } : {}) },
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Refused(0, { detail: "The server could not be reached. Check your connection, then try again." });
  }
  // An unexpected error page is HTML, not data.
  const data = await response.json().catch((error) => {
    if (error.name === "AbortError") throw error;
    return {};
  });
  // 422 is a form sent back with its mistakes marked, and 409 says where to go next. Both are answers, not failures.
  if (response.ok || (response.status === 422 && data.screen) || (response.status === 409 && data.go)) return data;
  throw new Refused(response.status, data);
}

const form = (values) => {
  if (values instanceof FormData) return values;
  const body = new FormData();
  Object.entries(values ?? {}).forEach(([name, value]) => body.append(name, value));
  return body;
};

export const session = {
  read: () => call("/api/session/"),
  start: (values) => call("/api/session/", { method: "POST", body: form(values) }),
  end: () => call("/api/session/", { method: "DELETE" }),
};

/** The data for a page lives at the page's own address, under /api/screens. */
export const readScreen = (address, signal) => call(`/api/screens${address}`, { signal });
export const sendScreen = (address, values) => call(`/api/screens${address}`, { method: "POST", body: form(values) });
