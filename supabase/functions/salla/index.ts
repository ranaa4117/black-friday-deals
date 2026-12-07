// Raghad Outlet — Salla orders (Supabase Edge Function "salla")
//
// Routes (all under https://<project>.supabase.co/functions/v1/salla):
//   POST /webhook     Salla sends order events here (signature checked). Event-driven: this is how orders stay up to date.
//   GET  /callback    Salla sends the admin back here after "Connect" (OAuth custom mode).
//   POST /admin       Admin page actions: connect | disconnect | sync | retry  (needs the Admin passcode key)
//   POST /continue    Internal: lets a long import continue in a fresh run (needs an internal signature).
//
// Read-only by design: the only calls to Salla's API are GET requests (see sallaGet). Nothing here can create,
// change, cancel or delete an order or a customer in Salla. There is no schedule, cron or polling: orders are
// imported once after connecting (last two calendar months, Asia/Riyadh), then kept up to date by Salla's
// events, plus a manual "Sync Now" button for recovery.
//
// Secrets (Supabase → Edge Functions → Secrets): SALLA_CLIENT_ID, SALLA_CLIENT_SECRET, SALLA_WEBHOOK_SECRET.
// SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are provided by Supabase automatically.

declare const EdgeRuntime: { waitUntil(p: Promise<unknown>): void } | undefined;

const SB_URL = Deno.env.get("SUPABASE_URL")!;
const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const CLIENT_ID = Deno.env.get("SALLA_CLIENT_ID") || "";
const CLIENT_SECRET = Deno.env.get("SALLA_CLIENT_SECRET") || "";
const WEBHOOK_SECRET = Deno.env.get("SALLA_WEBHOOK_SECRET") || "";
const SITE = Deno.env.get("SITE_URL") || "https://raghad-outlet.pages.dev/";
const SCOPE = Deno.env.get("SALLA_SCOPE") || "offline_access";
const FN_URL = SB_URL + "/functions/v1/salla";
const REDIRECT_URI = FN_URL + "/callback";
const API = "https://api.salla.dev/admin/v2";
const ACCOUNTS = "https://accounts.salla.sa";
const TZ = "Asia/Riyadh";
const RUN_BUDGET_MS = 110_000;       // one run of the function stops itself well before the platform limit and continues in a new run
const ALLOWED_ORIGINS = [/^https:\/\/raghad-outlet\.pages\.dev$/, /^https:\/\/[a-z0-9-]+\.raghad-outlet\.pages\.dev$/, /^https:\/\/ranaa4117\.github\.io$/, /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/];

// the order events the site listens to (Salla's names). Shipment events also refresh the order (tracking).
const ORDER_EVENTS = new Set([
  "order.created", "order.updated", "order.status.updated", "order.payment.updated", "order.products.updated",
  "order.total.price.updated", "order.coupon.updated", "order.shipping.address.updated", "order.cancelled", "order.refunded",
  "order.deleted", "order.shipment.creating", "order.shipment.created", "order.shipment.cancelled",
  "order.shipment.return.creating", "order.shipment.return.created", "order.shipment.return.cancelled",
]);

// ---------------------------------------------------------------- small helpers
const enc = new TextEncoder();
const hex = (b: ArrayBuffer) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
const sha256 = async (t: string) => hex(await crypto.subtle.digest("SHA-256", enc.encode(t)));
async function hmac(key: string, msg: string) {
  const k = await crypto.subtle.importKey("raw", enc.encode(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", k, enc.encode(msg)));
}
function safeEq(a: string, b: string) {
  if (a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const background = (p: Promise<unknown>) => { const q = p.catch((e) => console.error("background", e)); if (typeof EdgeRuntime !== "undefined") EdgeRuntime.waitUntil(q); };

function cors(req: Request): Record<string, string> {
  const o = req.headers.get("origin") || "";
  return ALLOWED_ORIGINS.some((r) => r.test(o))
    ? { "Access-Control-Allow-Origin": o, "Access-Control-Allow-Methods": "POST, OPTIONS", "Access-Control-Allow-Headers": "content-type, apikey, authorization, x-client-info", Vary: "Origin" }
    : {};
}
const json = (req: Request, body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...cors(req) } });

// ---------------------------------------------------------------- database (service role; server side only)
async function db(path: string, init: RequestInit & { prefer?: string } = {}) {
  const r = await fetch(SB_URL + "/rest/v1/" + path, {
    ...init,
    headers: { apikey: SERVICE, Authorization: "Bearer " + SERVICE, "Content-Type": "application/json", ...(init.prefer ? { Prefer: init.prefer } : {}), ...(init.headers || {}) },
  });
  if (!r.ok) throw new Error("database " + r.status + ": " + (await r.text()).slice(0, 300));
  const t = await r.text();
  return t ? JSON.parse(t) : null;
}
const rpc = (fn: string, args: Record<string, unknown>) => db("rpc/" + fn, { method: "POST", body: JSON.stringify(args) });
async function conn(): Promise<any> { return (await db("salla_conn?id=eq.1&select=*"))[0]; }
const setConn = (patch: Record<string, unknown>) => db("salla_conn?id=eq.1", { method: "PATCH", body: JSON.stringify({ ...patch, updated_at: new Date().toISOString() }) });
const log = (action: string, source: string, details: unknown = {}, order_id: number | null = null, event: string | null = null) =>
  db("salla_log", { method: "POST", body: JSON.stringify({ action, source, details, order_id, event }) }).catch((e) => console.error("log", e));
const problem = (key: string, kind: string, message: string, details = "", event: number | null = null) =>
  rpc("salla_problem", { p_key: key, p_kind: kind, p_message: message, p_details: details, p_event: event }).catch((e) => console.error("problem", e));
// tell an open admin page to refresh (no customer data in the message)
const ping = (kind: string) =>
  fetch(SB_URL + "/realtime/v1/api/broadcast", {
    method: "POST",
    headers: { apikey: SERVICE, Authorization: "Bearer " + SERVICE, "Content-Type": "application/json" },
    body: JSON.stringify({ messages: [{ topic: "salla-orders", event: "changed", payload: { kind, at: new Date().toISOString() } }] }),
  }).catch(() => null);

// ---------------------------------------------------------------- dates (Saudi time; no daylight saving: always UTC+3)
function riyadhToday(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}
// "today minus two calendar months" (31 Dec → 31 Oct, 30 Apr → 28/29 Feb)
function minusMonths(ymd: string, n: number): string {
  const [y, m, d] = ymd.split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1 - n, 1));
  const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  return new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth(), Math.min(d, last))).toISOString().slice(0, 10);
}
const addDays = (ymd: string, n: number) => new Date(Date.parse(ymd + "T00:00:00Z") + n * 864e5).toISOString().slice(0, 10);
// Salla dates: { date: "2026-12-07 13:29:10.000000", timezone: "Asia/Riyadh" } or a string
function sallaDate(v: any): string | null {
  if (!v) return null;
  const s = typeof v === "string" ? v : v.date;
  if (!s) return null;
  if (/[zZ]|[+-]\d\d:?\d\d$/.test(s)) { const t = Date.parse(s); return isNaN(t) ? null : new Date(t).toISOString(); }
  const tz = typeof v === "object" ? v.timezone || TZ : TZ;
  const off = /^(UTC|GMT|Z)$/i.test(tz) ? "Z" : "+03:00";   // the store's dates are Saudi time
  const t = Date.parse(s.trim().replace(" ", "T").replace(/(\.\d{3})\d+/, "$1") + off);
  return isNaN(t) ? null : new Date(t).toISOString();
}
const riyadhDay = (iso: string) => new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(iso));

// ---------------------------------------------------------------- Salla tokens (refreshed only when needed, one refresh at a time)
async function tokenRequest(params: Record<string, string>) {
  const r = await fetch(ACCOUNTS + "/oauth2/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
    body: new URLSearchParams({ client_id: CLIENT_ID, client_secret: CLIENT_SECRET, ...params }),
  });
  const t = await r.text();
  if (!r.ok) throw new Error("Salla token " + r.status + ": " + t.slice(0, 300));
  return JSON.parse(t);
}
function expiryOf(tok: any): string {
  const e = Number(tok.expires_in ?? tok.expires);
  if (!e) return new Date(Date.now() + 13 * 864e5).toISOString();
  return new Date(e > 1e9 ? e * 1000 : Date.now() + e * 1000).toISOString();   // Salla documents both a timestamp and seconds
}
async function saveTokens(tok: any, extra: Record<string, unknown> = {}) {
  await setConn({
    access_token: tok.access_token, refresh_token: tok.refresh_token ?? null, expires_at: expiryOf(tok),
    scope: tok.scope ?? null, refresh_lock_until: null, status: "connected", last_error: null, ...extra,
  });
}
async function refreshToken(): Promise<string> {
  if (await rpc("salla_claim_refresh", {})) {
    const c = await conn();
    if (!c.refresh_token) throw new Error("no refresh token");
    try {
      const tok = await tokenRequest({ grant_type: "refresh_token", refresh_token: c.refresh_token });
      await saveTokens(tok);
      return tok.access_token;
    } catch (e) {
      await setConn({ refresh_lock_until: null, status: "error", last_error: "token refresh failed" });
      await problem("token", "token", "تعذّر تجديد صلاحية الاتصال بسلة. اضغطي «ربط سلة» مرة أخرى.", String(e));
      throw e;
    }
  }
  // another run is refreshing right now: wait for its new token
  for (let i = 0; i < 15; i++) {
    await sleep(2000);
    const c = await conn();
    if (!c.refresh_lock_until || Date.parse(c.refresh_lock_until) < Date.now()) return c.access_token;
  }
  throw new Error("token refresh timeout");
}
async function accessToken(): Promise<string> {
  const c = await conn();
  if (c.status === "disconnected" || !c.access_token) throw new NotConnected();
  if (c.expires_at && Date.parse(c.expires_at) - Date.now() < 3600e3 && c.refresh_token) return refreshToken();
  return c.access_token;
}
class NotConnected extends Error { constructor() { super("Salla is not connected"); } }

// The ONLY way this function talks to Salla's API: GET requests (read-only).
async function sallaGet(path: string, query: Record<string, string | number> = {}): Promise<any> {
  const u = new URL(API + path);
  for (const [k, v] of Object.entries(query)) u.searchParams.set(k, String(v));
  let token = await accessToken(), refreshed = false;
  for (let attempt = 0; attempt < 5; attempt++) {
    const r = await fetch(u, { method: "GET", headers: { Authorization: "Bearer " + token, Accept: "application/json" } });
    if (r.status === 401 && !refreshed) { token = await refreshToken(); refreshed = true; continue; }
    if (r.status === 429 || r.status >= 500) {
      const wait = Number(r.headers.get("retry-after")) || Math.min(2 ** attempt * 2, 30);
      await sleep(wait * 1000);
      continue;
    }
    const t = await r.text();
    if (!r.ok) { const e = new Error("Salla " + r.status + " " + path + ": " + t.slice(0, 300)); (e as any).status = r.status; throw e; }
    return JSON.parse(t);
  }
  throw new Error("Salla busy " + path);
}

// ---------------------------------------------------------------- order data → the site's order record
const num = (v: any): number | null => {
  if (v == null || v === "") return null;
  if (typeof v === "number") return v;
  if (typeof v === "string") { const n = parseFloat(v.replace(/,/g, "")); return isNaN(n) ? null : n; }
  if (typeof v === "object") return num(v.amount ?? v.value ?? v.price);
  return null;
};
const cur = (v: any): string | null => (v && typeof v === "object" ? v.currency ?? (v.amount && v.amount.currency) ?? null : null);
function paymentStatus(o: any): string {
  const slug = String(o.status?.slug || o.status?.customized?.slug || "").toLowerCase();
  if (o.payment_status) return String(o.payment_status).toLowerCase();
  if (/refund/.test(slug)) return "refunded";
  if (/cancel/.test(slug)) return "cancelled";
  if (o.is_pending_payment || slug === "payment_pending") return "pending";
  if (String(o.payment_method || "").toLowerCase() === "cod") return /delivered|completed/.test(slug) ? "paid" : "cod";
  return "paid";
}
function normItems(list: any[]): any[] {
  return (list || []).map((it: any, i: number) => {
    const opts = (it.options || []).map((op: any) => {
      const v = op.value;
      const val = Array.isArray(v) ? v.map((x: any) => x?.name ?? x).join(", ") : typeof v === "object" && v ? v.name ?? v.value ?? "" : v ?? "";
      return [op.name, val].filter((x) => x !== "" && x != null).join(": ");
    }).filter(Boolean);
    const qty = num(it.quantity) ?? 1;
    const a = it.amounts || {};
    const unit = num(a.price_without_tax) ?? num(it.price) ?? num(a.price) ?? (num(a.total) != null && qty ? (num(a.total)! / qty) : null);
    return {
      item_id: num(it.id) ?? i + 1, product_id: num(it.product?.id ?? it.product_id), name: it.name ?? it.product?.name ?? null,
      sku: it.sku ?? it.product?.sku ?? null, variant: opts.join(" · ") || it.variant?.name || null, quantity: qty,
      unit_price: unit, total: num(a.total) ?? (unit != null ? unit * qty : null), currency: cur(a.total) ?? cur(a.price_without_tax) ?? it.currency ?? null,
    };
  });
}
function normOrder(o: any, fallbackUpdated: string | null) {
  const a = o.amounts || {};
  const disc = Array.isArray(a.discounts) ? a.discounts.reduce((s: number, d: any) => s + (num(d.discount ?? d.amount ?? d) || 0), 0) : num(a.discounts) ?? num(a.discount);
  const c = o.customer || {};
  const sh = o.shipping || {};
  const shipment = sh.shipment || (Array.isArray(o.shipments) ? o.shipments[o.shipments.length - 1] : null) || {};
  return {
    id: num(o.id), reference_id: o.reference_id != null ? String(o.reference_id) : null,
    created_at: sallaDate(o.date ?? o.created_at), updated_at: sallaDate(o.updated_at) ?? fallbackUpdated,
    status_slug: o.status?.customized?.slug || o.status?.slug || null, status_name: o.status?.customized?.name || o.status?.name || null,
    payment_status: paymentStatus(o), payment_method: o.payment_method ?? null,
    currency: cur(a.total) ?? cur(o.total) ?? o.currency ?? null,
    sub_total: num(a.sub_total), discount: disc ?? 0, shipping: num(a.shipping_cost), tax: num(a.tax?.amount ?? a.tax),
    cod_fee: num(a.cash_on_delivery), total: num(a.total) ?? num(o.total),
    customer: {
      name: c.full_name || [c.first_name, c.last_name].filter(Boolean).join(" ") || c.name || null,
      mobile: c.mobile ? String(c.mobile_code || "") + String(c.mobile) : null, email: c.email || null,
      city: (c.city && typeof c.city === "object" ? c.city.name : c.city) || null, country: (c.country && typeof c.country === "object" ? c.country.name : c.country) || null,
    },
    shipping_info: {
      company: sh.company?.name ?? sh.company ?? null,
      tracking_number: shipment.tracking_number ?? shipment.shipping_number ?? shipment.awb ?? sh.number ?? null,
      tracking_link: shipment.tracking_link ?? shipment.tracking_url ?? null,
      shipment_status: shipment.status ?? null,
      address: sh.address ? [sh.address.street_number, sh.address.block, sh.address.city, sh.address.country].filter(Boolean).join("، ") || sh.address.shipping_address || null : null,
    },
    raw: o,
  };
}
// read the latest copy of one order (and its items) from Salla, then save it
async function readOrder(id: number, source: string, event: string | null = null, payload: any = null) {
  let order: any = null, items: any[] | null = null, from = "salla";
  try {
    order = (await sallaGet("/orders/" + id)).data;
    try { items = (await sallaGet("/orders/items", { order_id: id })).data; } catch { /* items come with the order too */ }
  } catch (e) {
    // the event itself is signed by Salla and carries the full order: use it when the API can't be reached
    if (payload && payload.id && (e instanceof NotConnected || (e as any).status === 401 || (e as any).status === 403 || (e as any).status === 404)) { order = payload; from = "event"; }
    else throw e;
  }
  const n = normOrder(order, event ? new Date().toISOString() : null);
  if (!n.id) n.id = id;
  const res = await rpc("salla_upsert_order", { p_order: n, p_items: normItems(items && items.length ? items : order.items), p_source: source, p_event: event });
  return { ...res, from, created_at: n.created_at };
}

// ---------------------------------------------------------------- import: every order of the last two calendar months (all pages)
async function startImport(kind: "initial" | "manual") {
  const c = await conn();
  const st = c.import_state || {};
  if (st.running && Date.now() - Date.parse(st.heartbeat || 0) < 4 * 60e3) return { ok: false, busy: true, state: st };
  const to = riyadhToday(), from = minusMonths(to, 2);
  const job = kind + ":" + new Date().toISOString();
  await db("salla_import_queue?order_id=gte.0", { method: "DELETE" });
  const state = { job, kind, running: true, phase: "list", from, to, page: 1, total_pages: null, listed: 0, done: 0, added: 0, updated: 0, failed: 0, started_at: new Date().toISOString(), heartbeat: new Date().toISOString() };
  await setConn({ import_state: state });
  await log(kind === "initial" ? "import_started" : "sync_started", kind === "initial" ? "import" : "manual", { from, to });
  background(runImport(job));
  return { ok: true, state };
}
async function runImport(job: string) {
  const t0 = Date.now();
  let c = await conn();
  let st = c.import_state;
  if (!st || st.job !== job || !st.running) return;
  const source = st.kind === "initial" ? "import" : "manual";
  const save = async () => { st.heartbeat = new Date().toISOString(); await setConn({ import_state: st }); };
  try {
    // 1) list every page, in order, until the last one (Salla: pages must be read in sequence)
    while (st.phase === "list") {
      if (Date.now() - t0 > RUN_BUDGET_MS) return await continueLater(job, st, save);
      // Salla's from_date/to_date are "created after/before": ask one day wider, then keep only the Saudi dates we want
      const r = await sallaGet("/orders", { from_date: addDays(st.from, -1), to_date: addDays(st.to, 1), page: st.page, per_page: 30, sort_by: "created_at-asc" });
      const rows = r.data || [];
      const keep = rows.filter((o: any) => { const d = sallaDate(o.date); if (!d) return true; const day = riyadhDay(d); return day >= st.from && day <= st.to; });
      if (keep.length) await db("salla_import_queue", { method: "POST", prefer: "resolution=ignore-duplicates", body: JSON.stringify(keep.map((o: any) => ({ order_id: o.id, job }))) });
      st.listed += keep.length;
      const p = r.pagination || {};
      st.total_pages = p.totalPages ?? st.total_pages;
      const more = p.totalPages ? st.page < p.totalPages : !!(p.links && p.links.next) || rows.length >= 30;
      if (more && rows.length) st.page++;
      else st.phase = "details";
      await save();
    }
    // 2) read each order in full (items, totals, customer, shipping) and save it — duplicates are impossible (Salla order id is the key)
    while (st.phase === "details") {
      const batch: { order_id: number }[] = await db(`salla_import_queue?job=eq.${encodeURIComponent(job)}&select=order_id&order=order_id&limit=10`);
      if (!batch.length) { st.phase = "done"; break; }
      for (const { order_id } of batch) {
        if (Date.now() - t0 > RUN_BUDGET_MS) return await continueLater(job, st, save);
        try {
          const r = await readOrder(order_id, source);
          if (r.action === "imported" || r.action === "created") st.added++;
          else if (r.action === "updated") st.updated++;
        } catch (e) {
          st.failed++;
          await problem("import:" + order_id, "import-failed", `تعذّر استيراد الطلب رقم ${order_id} من سلة. اضغطي «مزامنة الآن» للمحاولة مرة أخرى.`, String(e));
        }
        st.done++;
        await db("salla_import_queue?order_id=eq." + order_id, { method: "DELETE" });
      }
      await save();
    }
    st.running = false; st.finished_at = new Date().toISOString();
    const patch: Record<string, unknown> = { import_state: st, last_sync_at: st.finished_at };
    if (st.kind === "initial") patch.initial_import_at = st.finished_at;
    await setConn(patch);
    await log("import_finished", source, { from: st.from, to: st.to, listed: st.listed, added: st.added, updated: st.updated, failed: st.failed });
    if (!st.failed) await db("salla_problems?kind=eq.import-failed&resolved_at=is.null", { method: "PATCH", body: JSON.stringify({ resolved_at: new Date().toISOString() }) });
    await ping("import");
  } catch (e) {
    st.running = false; st.error = String(e).slice(0, 300); st.finished_at = new Date().toISOString();
    await setConn({ import_state: st, last_error: "import failed" });
    await problem("import-run", "import-failed", st.kind === "initial" ? "توقّف الاستيراد الأول لطلبات سلة قبل أن يكتمل. اضغطي «مزامنة الآن» لإكماله." : "توقّفت المزامنة اليدوية قبل أن تكتمل. اضغطي «مزامنة الآن» مرة أخرى.", String(e));
    await ping("import");
  }
}
// a run of the function has a time limit, so a long import hands itself to a new run (this is a continuation, not a schedule)
async function continueLater(job: string, st: any, save: () => Promise<void>) {
  await save();
  const sig = await hmac(SERVICE, "continue:" + job);
  await fetch(FN_URL + "/continue", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ job, sig }) });
}

// ---------------------------------------------------------------- webhook: Salla events
async function verifyWebhook(req: Request, body: string): Promise<boolean> {
  if (!WEBHOOK_SECRET) return false;
  const strategy = (req.headers.get("x-salla-security-strategy") || "").toLowerCase();
  const sig = (req.headers.get("x-salla-signature") || "").trim().toLowerCase();
  if (sig) {
    const expected = await hmac(WEBHOOK_SECRET, body);
    if (safeEq(sig, expected)) return true;
  }
  if (strategy === "token" || !sig) {
    const auth = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "").trim();
    if (auth && safeEq(auth, WEBHOOK_SECRET)) return true;
  }
  return false;
}
async function handleWebhook(req: Request) {
  const body = await req.text();
  if (!(await verifyWebhook(req, body))) {
    await problem("webhook-signature", "webhook-signature", WEBHOOK_SECRET ? "وصل إشعار إلى رابط سلة بتوقيع غير صحيح، فرُفض ولم يُحفظ. إذا تكرر بعد تغيير المفتاح السري في سلة، حدّثي SALLA_WEBHOOK_SECRET في Supabase." : "المفتاح السري لإشعارات سلة (SALLA_WEBHOOK_SECRET) غير مضاف في Supabase، لذلك تُرفض كل الإشعارات.", "strategy=" + (req.headers.get("x-salla-security-strategy") || "-"));
    return new Response("invalid signature", { status: 401 });
  }
  let p: any;
  try { p = JSON.parse(body); } catch { return new Response("bad json", { status: 400 }); }
  const event = String(p.event || "");
  const data = p.data || {};
  const orderId = event.startsWith("order.") ? num(data.id ?? data.order_id ?? data.order?.id) : null;
  const hash = await sha256(body);
  // the same event delivered twice → one row; already done → answer OK without doing it again
  const ins = await db("salla_events?on_conflict=body_hash", {
    method: "POST", prefer: "resolution=ignore-duplicates,return=representation",
    body: JSON.stringify({ event, merchant_id: num(p.merchant), order_id: orderId, body_hash: hash, payload: p }),
  });
  let ev = ins && ins[0];
  if (!ev) {
    ev = (await db("salla_events?body_hash=eq." + hash + "&select=*"))[0];
    await db("salla_events?id=eq." + ev.id, { method: "PATCH", body: JSON.stringify({ deliveries: (ev.deliveries || 1) + 1 }) });
    if (ev.status === "processed" || ev.status === "ignored") return new Response(JSON.stringify({ ok: true, duplicate: true }), { status: 200 });
  }
  const r = await processEvent(ev.id, p);
  return new Response(JSON.stringify(r), { status: r.ok ? 200 : 500 });   // 500 → Salla sends it again (3 tries, ~5 min apart)
}
async function processEvent(id: number, p: any, manual = false): Promise<{ ok: boolean; [k: string]: unknown }> {
  const event = String(p.event || "");
  const data = p.data || {};
  const now = new Date().toISOString();
  const mark = (patch: Record<string, unknown>) => db("salla_events?id=eq." + id, { method: "PATCH", body: JSON.stringify(patch) });
  const ev = (await db("salla_events?id=eq." + id + "&select=attempts"))[0] || { attempts: 0 };
  try {
    const c = await conn();
    if (c.merchant_id && p.merchant && Number(p.merchant) !== Number(c.merchant_id) && event !== "app.store.authorize") {
      await mark({ status: "ignored", note: "متجر آخر", processed_at: now, attempts: ev.attempts + 1 });
      return { ok: true, ignored: "other store" };
    }
    if (event === "app.store.authorize") {
      // Salla "easy mode" sends the tokens as an event
      await saveTokens(data, { merchant_id: num(p.merchant), connected_at: now, disconnected_at: null });
      await fillStoreInfo();
      await log("connected", "webhook", { via: "app.store.authorize" });
      if (!c.initial_import_at) await startImport("initial");
    } else if (event === "app.uninstalled" || event === "app.store.uninstalled") {
      await setConn({ status: "disconnected", access_token: null, refresh_token: null, expires_at: null, disconnected_at: now });
      await log("disconnected", "webhook", { via: event });
    } else if (ORDER_EVENTS.has(event)) {
      const orderId = num(data.id ?? data.order_id ?? data.order?.id);
      if (!orderId) throw new Error("event without order id");
      if (c.status === "disconnected") {
        await mark({ status: "ignored", note: "سلة غير مربوطة", processed_at: now, attempts: ev.attempts + 1 });
        return { ok: true, ignored: "disconnected" };
      }
      if (event === "order.deleted") {
        // keep the record (history is preserved), only flag it
        await db("salla_orders?salla_id=eq." + orderId, { method: "PATCH", body: JSON.stringify({ deleted_in_salla: true, last_synced_at: now }) });
        await log("deleted", "webhook", { note: "حُذف في سلة — السجل محفوظ هنا" }, orderId, event);
      } else {
        const payloadOrder = data.id && (data.amounts || data.items) ? data : null;
        await readOrder(orderId, manual ? "manual" : "webhook", event, payloadOrder);
      }
    } else {
      await mark({ status: "ignored", note: "حدث لا يخص الطلبات", processed_at: now, attempts: ev.attempts + 1 });
      return { ok: true, ignored: event };
    }
    await mark({ status: "processed", error: null, processed_at: now, attempts: ev.attempts + 1 });
    await setConn({ last_event_at: now, last_event_type: event });
    await db("salla_problems?event_id=eq." + id + "&resolved_at=is.null", { method: "PATCH", body: JSON.stringify({ resolved_at: now }) }).catch(() => null);
    await ping("event");
    return { ok: true };
  } catch (e) {
    const msg = String(e).slice(0, 500);
    await mark({ status: "failed", error: msg, attempts: ev.attempts + 1 }).catch(() => null);
    await problem("event:" + id, "webhook-failed",
      `لم يُحفظ تحديث من سلة (${event || "حدث"}${data.id ? " للطلب " + (data.reference_id || data.id) : ""}). سلة تعيد إرساله تلقائياً حتى ٣ مرات؛ ويمكنك الضغط على «إعادة المحاولة».`, msg, id);
    await ping("problem");
    return { ok: false, error: msg };
  }
}
async function fillStoreInfo() {
  try {
    const c = await conn();
    const r = await fetch(ACCOUNTS + "/oauth2/user/info", { headers: { Authorization: "Bearer " + c.access_token, Accept: "application/json" } });
    if (!r.ok) return;
    const m = (await r.json()).data?.merchant || {};
    await setConn({ merchant_id: num(m.id) ?? c.merchant_id, store_name: m.name ?? null, store_domain: m.domain ?? null });
  } catch { /* store name is only for display */ }
}

// ---------------------------------------------------------------- OAuth (custom mode) — Connect button
async function handleCallback(url: URL) {
  const back = (q: string) => Response.redirect(SITE + "?salla=" + q + "#admin-salla", 302);
  const code = url.searchParams.get("code"), state = url.searchParams.get("state") || "";
  if (url.searchParams.get("error")) { await problem("oauth", "token", "أُلغي ربط سلة أو رفضته سلة.", url.searchParams.get("error_description") || url.searchParams.get("error") || ""); return back("cancelled"); }
  if (!code || !state) return back("error");
  const del = await db("salla_oauth_state?state=eq." + encodeURIComponent(state), { method: "DELETE", prefer: "return=representation" });
  if (!del || !del[0] || Date.now() - Date.parse(del[0].created_at) > 20 * 60e3) return back("expired");
  try {
    const tok = await tokenRequest({ grant_type: "authorization_code", code, redirect_uri: REDIRECT_URI });
    await saveTokens(tok, { connected_at: new Date().toISOString(), disconnected_at: null });
    await fillStoreInfo();
    await log("connected", "admin", { scope: tok.scope ?? null });
    await db("salla_problems?kind=eq.token&resolved_at=is.null", { method: "PATCH", body: JSON.stringify({ resolved_at: new Date().toISOString() }) });
    const c = await conn();
    if (!c.initial_import_at) await startImport("initial");
    await ping("connected");
    return back("connected");
  } catch (e) {
    await problem("oauth", "token", "لم يكتمل ربط سلة: سلة لم تقبل رمز الدخول. تأكدي من Client ID و Client Secret ورابط الرجوع في بوابة شركاء سلة.", String(e));
    return back("error");
  }
}

// ---------------------------------------------------------------- admin actions
async function handleAdmin(req: Request) {
  let b: any;
  try { b = await req.json(); } catch { return json(req, { error: "bad request" }, 400); }
  const ok = await rpc("admin_ok", { p_key: String(b.key || "") }).catch(() => false);
  if (ok !== true) return json(req, { error: "not authorized" }, 401);
  switch (b.action) {
    case "connect": {
      if (!CLIENT_ID || !CLIENT_SECRET) return json(req, { error: "missing_app_keys" }, 400);
      const state = crypto.randomUUID() + crypto.randomUUID();
      await db("salla_oauth_state?created_at=lt." + new Date(Date.now() - 864e5).toISOString(), { method: "DELETE" });
      await db("salla_oauth_state", { method: "POST", body: JSON.stringify({ state }) });
      const u = new URL(ACCOUNTS + "/oauth2/auth");
      u.search = new URLSearchParams({ client_id: CLIENT_ID, response_type: "code", redirect_uri: REDIRECT_URI, scope: SCOPE, state }).toString();
      return json(req, { url: u.toString() });
    }
    case "disconnect": {
      // the tokens are deleted here; the orders already saved stay (history is kept)
      await setConn({ status: "disconnected", access_token: null, refresh_token: null, expires_at: null, disconnected_at: new Date().toISOString(), import_state: {} });
      await log("disconnected", "admin", {});
      await ping("disconnected");
      return json(req, { ok: true });
    }
    case "sync": {
      const c = await conn();
      if (c.status === "disconnected" || !c.access_token) return json(req, { error: "not_connected" }, 400);
      return json(req, await startImport(c.initial_import_at ? "manual" : "initial"));
    }
    case "retry": {
      const id = Number(b.event);
      const ev = (await db("salla_events?id=eq." + id + "&select=*"))[0];
      if (!ev) return json(req, { error: "not found" }, 404);
      return json(req, await processEvent(ev.id, ev.payload, true));
    }
    case "status":
      return json(req, { ok: true, configured: { client: !!CLIENT_ID && !!CLIENT_SECRET, webhook: !!WEBHOOK_SECRET }, webhook_url: FN_URL + "/webhook", redirect_uri: REDIRECT_URI });
  }
  return json(req, { error: "unknown action" }, 400);
}

// ---------------------------------------------------------------- router
Deno.serve(async (req) => {
  const url = new URL(req.url);
  const route = url.pathname.replace(/\/+$/, "").split("/").pop();
  try {
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(req) });
    if (route === "webhook" && req.method === "POST") return await handleWebhook(req);
    if (route === "callback" && req.method === "GET") return await handleCallback(url);
    if (route === "admin" && req.method === "POST") return await handleAdmin(req);
    if (route === "continue" && req.method === "POST") {
      const { job, sig } = await req.json();
      if (!job || !sig || !safeEq(String(sig), await hmac(SERVICE, "continue:" + job))) return new Response("no", { status: 401 });
      background(runImport(job));
      return new Response("ok");
    }
    return new Response("Raghad Outlet — Salla", { status: 404 });
  } catch (e) {
    console.error(e);
    if (route === "webhook") await problem("webhook-crash", "webhook-failed", "حدث خطأ أثناء استقبال إشعار من سلة. سلة تعيد إرساله تلقائياً.", String(e));
    return new Response(JSON.stringify({ error: "server error" }), { status: 500, headers: { "Content-Type": "application/json", ...cors(req) } });
  }
});
