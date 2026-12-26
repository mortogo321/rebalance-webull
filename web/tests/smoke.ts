/** Uses the running site like a browser without JavaScript: make smoke */

import { equal, match, ok } from "node:assert/strict";

const SITE = `http://localhost:${process.env.WEB_PORT || 3000}`;
// The first run comes with the next check of the API
const RUN_TIMEOUT = 60_000;

const ENTITIES: Record<string, string> = {
  "&quot;": '"',
  "&#x27;": "'",
  "&lt;": "<",
  "&gt;": ">",
  "&amp;": "&",
};

function decode(html: string): string {
  return html.replace(/&(quot|#x27|lt|gt|amp);/g, (entity) => ENTITIES[entity] ?? entity);
}

/** Read the forms of a page, with the values that a browser would send. */
function readForms(html: string) {
  const forms: { fields: FormData; text: string }[] = [];
  new HTMLRewriter()
    .on("form", {
      element() {
        forms.push({ fields: new FormData(), text: "" });
      },
      text({ text }) {
        const form = forms.at(-1);
        if (form) {
          form.text += text;
        }
      },
    })
    .on("form input, form button", {
      element(field) {
        const name = field.getAttribute("name");
        const isOff = field.getAttribute("type") === "checkbox" && !field.hasAttribute("checked");
        if (name && !isOff) {
          forms.at(-1)?.fields.append(decode(name), decode(field.getAttribute("value") ?? ""));
        }
      },
    })
    .transform(html);
  return forms;
}

class Browser {
  path = "/";
  status = 0;
  html = "";
  private readonly cookies = new Map<string, string>();

  /** Open a page, and go on to the next one if it says so. */
  async open(path: string, options: RequestInit = {}): Promise<void> {
    const cookies = [...this.cookies].map(([name, value]) => `${name}=${value}`).join("; ");
    const headers = { Origin: SITE, Cookie: cookies };
    const response = await fetch(SITE + path, { ...options, headers, redirect: "manual" });
    for (const header of response.headers.getSetCookie()) {
      const cookie = Bun.Cookie.parse(header);
      ok(cookie.httpOnly, `Scripts can read the cookie ${cookie.name}`);
      if (cookie.isExpired()) {
        this.cookies.delete(cookie.name);
      } else {
        this.cookies.set(cookie.name, cookie.value);
      }
    }
    const location = response.headers.get("Location");
    if (location) {
      const target = new URL(location, SITE);
      equal(target.origin, SITE);
      return this.open(target.pathname);
    }
    this.path = path;
    this.status = response.status;
    this.html = await response.text();
  }

  /** Send the form with this button. Fields without a new value stay as they are. */
  async send(button: string, values: Record<string, string> = {}): Promise<void> {
    const form = readForms(this.html).find(({ text }) => text.includes(button));
    ok(form, `${this.path} has no button "${button}"`);
    for (const [name, value] of Object.entries(values)) {
      form.fields.set(name, value);
    }
    await this.open(this.path, { method: "POST", body: form.fields });
  }

  /** Create a new user, who is logged in then. */
  async signUp(): Promise<{ email: string; password: string }> {
    const user = { email: `${crypto.randomUUID()}@example.com`, password: crypto.randomUUID() };
    await this.open("/signup");
    await this.send("Sign up", user);
    equal(this.path, "/");
    ok(this.html.includes(user.email), "The page does not show who is logged in");
    return user;
  }
}

const browser = new Browser();
await browser.open("/");
equal(browser.path, "/login");
const user = await browser.signUp();

await browser.open("/bots/new");
await browser.send("Create the bot", { name: "Smoke test" });
match(browser.path, /^\/bots\/[0-9a-f-]{36}$/);
const bot = browser.path;

await browser.send("Start", { action: "start" });
const end = Date.now() + RUN_TIMEOUT;
while (!browser.html.includes("succeeded")) {
  ok(Date.now() < end, "The first run did not succeed in time");
  await Bun.sleep(1000);
  await browser.open(bot);
}
match(browser.html, /Buy.*AAPL/s);

await browser.open("/transactions");
match(browser.html, /Buy.*AAPL.*Smoke test.*Paper money/s);

// Others must not even find out that this bot exists
const other = new Browser();
await other.signUp();
await other.open("/transactions");
match(other.html, /Your bots have not traded yet/);
for (const path of [bot, `${bot}/edit`, "/bots/abc", "/nothing"]) {
  await other.open(path);
  equal(other.status, 404, `${path} answers ${other.status} for another user`);
}

await browser.open(bot);
await browser.send("Pause", { action: "pause" });
await browser.send("Delete");
equal(browser.path, "/");
await browser.open(bot);
equal(browser.status, 404);
await browser.open("/transactions");
match(browser.html, /Smoke test/, "The transactions are gone, together with the bot");

await browser.open("/connection");
match(browser.html, /paper money/);
await browser.send("Log out");
equal(browser.path, "/login");
await browser.send("Log in", { ...user, password: "wrong" });
match(browser.html, /Invalid login credentials/);
await browser.send("Log in", user);
equal(browser.path, "/");

console.log("Everything works: login, bots, the first run, the transactions and logout.");
