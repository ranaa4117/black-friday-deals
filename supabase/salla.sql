-- ============================================================================
-- Raghad Outlet — Salla orders (run once in Supabase → SQL Editor; safe to run again)
-- Needs analytics.sql first (it creates admin_keys / admin_ok, the Admin passcode check).
--
-- What this stores: orders of the RAGHAD OUTLET store on Salla, read-only copies.
--   * Nothing here can create, change, cancel or delete anything in Salla.
--   * Customer names and contact details are private: every table has row level security with
--     NO policies, so the website's public key can't read any of them. The admin page reads them only
--     through the salla_admin_* functions below, which need the Admin passcode key.
--   * Salla tokens live in salla_conn and are never returned by any function the website can call.
--   * Writes happen only from the "salla" Edge Function, which uses the service role key (server side).
-- ============================================================================

-- one row: the connection to Salla (tokens stay on the server)
create table if not exists public.salla_conn (
  id                 int primary key default 1 check (id = 1),
  status             text not null default 'disconnected',   -- connected | disconnected | error
  merchant_id        bigint,
  store_name         text,
  store_domain       text,
  access_token       text,
  refresh_token      text,
  expires_at         timestamptz,
  scope              text,
  connected_at       timestamptz,
  disconnected_at    timestamptz,
  refresh_lock_until timestamptz,
  import_state       jsonb not null default '{}'::jsonb,       -- progress of the first import / Sync Now
  initial_import_at  timestamptz,                               -- when the first two-month import finished
  last_event_at      timestamptz,
  last_event_type    text,
  last_sync_at       timestamptz,
  last_error         text,
  updated_at         timestamptz not null default now()
);
insert into public.salla_conn (id) values (1) on conflict (id) do nothing;

-- one-time "state" values for the Connect button (protects the sign-in against forgery)
create table if not exists public.salla_oauth_state (state text primary key, created_at timestamptz not null default now());

-- orders (one row per Salla order; the Salla order id is the key, so an order is never stored twice)
create table if not exists public.salla_orders (
  salla_id          bigint primary key,
  reference_id      text,
  created_at_salla  timestamptz not null,
  updated_at_salla  timestamptz,
  status_slug       text,
  status_name       text,
  payment_status    text,          -- paid | pending | cod | refunded | cancelled | unknown (worked out from Salla's order data)
  payment_method    text,
  currency          text,
  sub_total         numeric(14,2),
  discount          numeric(14,2),
  shipping          numeric(14,2),
  tax               numeric(14,2),
  cod_fee           numeric(14,2),
  total             numeric(14,2),
  customer          jsonb,         -- name, mobile, email, city, country (admin only)
  shipping_info     jsonb,         -- company, tracking number/link, shipment status, address (admin only)
  raw               jsonb,         -- the full order as Salla returned it (admin only)
  content_hash      text,
  deleted_in_salla  boolean not null default false,
  first_source      text,          -- import | webhook | manual
  first_seen_at     timestamptz not null default now(),
  last_synced_at    timestamptz not null default now()
);
create index if not exists salla_orders_created_idx on public.salla_orders (created_at_salla desc);
create index if not exists salla_orders_status_idx on public.salla_orders (status_slug);

create table if not exists public.salla_order_items (
  order_id    bigint not null references public.salla_orders (salla_id) on delete cascade,
  item_id     bigint not null,
  product_id  bigint,
  name        text,
  sku         text,
  variant     text,
  quantity    numeric(12,2),
  unit_price  numeric(14,2),
  total       numeric(14,2),
  currency    text,
  primary key (order_id, item_id)
);

-- every event Salla sends (raw, so a failed one can be processed again); duplicates share body_hash
create table if not exists public.salla_events (
  id            bigserial primary key,
  received_at   timestamptz not null default now(),
  event         text,
  merchant_id   bigint,
  order_id      bigint,
  body_hash     text not null unique,
  payload       jsonb,
  status        text not null default 'received',   -- received | processed | failed | ignored
  attempts      int not null default 0,
  deliveries    int not null default 1,             -- how many times Salla sent this same event
  error         text,
  note          text,
  processed_at  timestamptz
);
create index if not exists salla_events_at_idx on public.salla_events (received_at desc);
create index if not exists salla_events_type_idx on public.salla_events (event, received_at desc);

-- activity / audit log: every import and every later change of an order
create table if not exists public.salla_log (
  id        bigserial primary key,
  at        timestamptz not null default now(),
  order_id  bigint,
  action    text not null,   -- imported | created | updated | no_change | deleted | connected | disconnected | import_started | import_finished | sync_started
  source    text,            -- import | webhook | manual | admin
  event     text,            -- Salla event name, when it came from an event
  details   jsonb
);
create index if not exists salla_log_at_idx on public.salla_log (at desc);
create index if not exists salla_log_order_idx on public.salla_log (order_id, at desc);

-- Problems & Fixes for Salla (failed imports, rejected or failed events, connection problems)
create table if not exists public.salla_problems (
  id           bigserial primary key,
  key          text unique,        -- same problem again → counted on the same row
  at           timestamptz not null default now(),
  last_at      timestamptz not null default now(),
  n            int not null default 1,
  kind         text not null,      -- webhook-signature | webhook-failed | import-failed | token | api | unsupported-event
  message      text not null,      -- simple Arabic
  details      text,
  event_id     bigint,
  resolved_at  timestamptz
);

-- orders still to read during an import (lets a long import continue where it stopped)
create table if not exists public.salla_import_queue (order_id bigint primary key, job text not null, added_at timestamptz not null default now());

alter table public.salla_conn          enable row level security;
alter table public.salla_oauth_state   enable row level security;
alter table public.salla_orders        enable row level security;
alter table public.salla_order_items   enable row level security;
alter table public.salla_events        enable row level security;
alter table public.salla_log           enable row level security;
alter table public.salla_problems      enable row level security;
alter table public.salla_import_queue  enable row level security;
revoke all on public.salla_conn, public.salla_oauth_state, public.salla_orders, public.salla_order_items,
              public.salla_events, public.salla_log, public.salla_problems, public.salla_import_queue from anon, authenticated;
grant all on public.salla_conn, public.salla_oauth_state, public.salla_orders, public.salla_order_items,
             public.salla_events, public.salla_log, public.salla_problems, public.salla_import_queue to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on function public.admin_ok(text) to service_role;

-- ---------------------------------------------------------------------------------------------
-- server side (Edge Function only): add or update one order + its items, and log what changed
-- p_order: normalized order (see supabase/functions/salla/index.ts → normOrder); p_items: array of items
-- ---------------------------------------------------------------------------------------------
create or replace function public.salla_upsert_order(p_order jsonb, p_items jsonb, p_source text, p_event text default null)
returns jsonb language plpgsql security definer set search_path = public as $$
declare
  oid bigint := (p_order->>'id')::bigint;
  old public.salla_orders%rowtype;
  h text := md5((p_order - 'raw')::text || coalesce(p_items, '[]'::jsonb)::text);
  act text; ch jsonb := '{}'::jsonb;
begin
  if oid is null then raise exception 'order without id'; end if;
  select * into old from public.salla_orders where salla_id = oid for update;
  if not found then
    act := case when p_source = 'webhook' then 'created' else 'imported' end;
    insert into public.salla_orders (salla_id, reference_id, created_at_salla, updated_at_salla, status_slug, status_name, payment_status,
      payment_method, currency, sub_total, discount, shipping, tax, cod_fee, total, customer, shipping_info, raw, content_hash, first_source)
    values (oid, p_order->>'reference_id', coalesce((p_order->>'created_at')::timestamptz, now()), (p_order->>'updated_at')::timestamptz,
      p_order->>'status_slug', p_order->>'status_name', p_order->>'payment_status', p_order->>'payment_method', p_order->>'currency',
      (p_order->>'sub_total')::numeric, (p_order->>'discount')::numeric, (p_order->>'shipping')::numeric, (p_order->>'tax')::numeric,
      (p_order->>'cod_fee')::numeric, (p_order->>'total')::numeric, p_order->'customer', p_order->'shipping_info', p_order->'raw', h, p_source);
  else
    if old.content_hash is not distinct from h and not old.deleted_in_salla then
      act := 'no_change';
    else
      act := 'updated';
      if old.status_slug is distinct from p_order->>'status_slug' then ch := ch || jsonb_build_object('status', jsonb_build_array(old.status_name, p_order->>'status_name')); end if;
      if old.payment_status is distinct from p_order->>'payment_status' then ch := ch || jsonb_build_object('payment', jsonb_build_array(old.payment_status, p_order->>'payment_status')); end if;
      if old.total is distinct from (p_order->>'total')::numeric then ch := ch || jsonb_build_object('total', jsonb_build_array(old.total, (p_order->>'total')::numeric)); end if;
      if old.shipping_info is distinct from p_order->'shipping_info' then ch := ch || jsonb_build_object('shipping', true); end if;
    end if;
    update public.salla_orders set reference_id = p_order->>'reference_id',
      created_at_salla = coalesce((p_order->>'created_at')::timestamptz, created_at_salla),
      updated_at_salla = coalesce((p_order->>'updated_at')::timestamptz, updated_at_salla),
      status_slug = p_order->>'status_slug', status_name = p_order->>'status_name', payment_status = p_order->>'payment_status',
      payment_method = p_order->>'payment_method', currency = p_order->>'currency',
      sub_total = (p_order->>'sub_total')::numeric, discount = (p_order->>'discount')::numeric, shipping = (p_order->>'shipping')::numeric,
      tax = (p_order->>'tax')::numeric, cod_fee = (p_order->>'cod_fee')::numeric, total = (p_order->>'total')::numeric,
      customer = p_order->'customer', shipping_info = p_order->'shipping_info', raw = p_order->'raw', content_hash = h,
      deleted_in_salla = false, last_synced_at = now()
    where salla_id = oid;
  end if;
  if act <> 'no_change' then
    delete from public.salla_order_items where order_id = oid;
    insert into public.salla_order_items (order_id, item_id, product_id, name, sku, variant, quantity, unit_price, total, currency)
    select oid, coalesce((i->>'item_id')::bigint, ord), (i->>'product_id')::bigint, i->>'name', i->>'sku', i->>'variant',
           (i->>'quantity')::numeric, (i->>'unit_price')::numeric, (i->>'total')::numeric, i->>'currency'
    from jsonb_array_elements(coalesce(p_items, '[]'::jsonb)) with ordinality as t(i, ord)
    on conflict (order_id, item_id) do nothing;
  end if;
  -- the log keeps every change; a manual/initial re-read that found nothing new isn't logged (only events are)
  if act <> 'no_change' or p_source = 'webhook' then
    insert into public.salla_log (order_id, action, source, event, details)
    values (oid, act, p_source, p_event, jsonb_build_object('ref', p_order->>'reference_id', 'status', p_order->>'status_name',
            'payment', p_order->>'payment_status', 'total', (p_order->>'total')::numeric) || case when ch = '{}'::jsonb then '{}'::jsonb else jsonb_build_object('changes', ch) end);
  end if;
  return jsonb_build_object('action', act, 'changes', ch);
end $$;
revoke all on function public.salla_upsert_order(jsonb, jsonb, text, text) from public, anon, authenticated;
grant execute on function public.salla_upsert_order(jsonb, jsonb, text, text) to service_role;

-- server side: record a problem (same key → one row, counted)
create or replace function public.salla_problem(p_key text, p_kind text, p_message text, p_details text default null, p_event bigint default null)
returns void language sql security definer set search_path = public as $$
  insert into public.salla_problems (key, kind, message, details, event_id)
  values (p_key, p_kind, p_message, left(p_details, 4000), p_event)
  on conflict (key) do update set n = salla_problems.n + 1, last_at = now(), message = excluded.message,
    details = excluded.details, event_id = coalesce(excluded.event_id, salla_problems.event_id), resolved_at = null;
$$;
revoke all on function public.salla_problem(text, text, text, text, bigint) from public, anon, authenticated;
grant execute on function public.salla_problem(text, text, text, text, bigint) to service_role;

-- server side: one refresh of the Salla token at a time (Salla cancels everything if a refresh token is used twice)
create or replace function public.salla_claim_refresh() returns boolean language plpgsql security definer set search_path = public as $$
begin
  update public.salla_conn set refresh_lock_until = now() + interval '45 seconds'
  where id = 1 and (refresh_lock_until is null or refresh_lock_until < now());
  return found;
end $$;
revoke all on function public.salla_claim_refresh() from public, anon, authenticated;
grant execute on function public.salla_claim_refresh() to service_role;

-- ---------------------------------------------------------------------------------------------
-- admin page (needs the Admin passcode key). Dates are Saudi dates (Asia/Riyadh), both days included.
-- ---------------------------------------------------------------------------------------------
create or replace function public.salla_admin_overview(p_key text, p_from date, p_to date, p_status text default null, p_pay text default null)
returns jsonb language plpgsql security definer set search_path = public stable as $$
declare c public.salla_conn%rowtype; res jsonb;
begin
  if not public.admin_ok(p_key) then raise exception 'not authorized' using errcode = '42501'; end if;
  select * into c from public.salla_conn where id = 1;
  with o as (
    select * from public.salla_orders
    where (created_at_salla at time zone 'Asia/Riyadh')::date between p_from and p_to
      and (p_status is null or p_status = '' or status_slug = p_status)
      and (p_pay is null or p_pay = '' or payment_status = p_pay)
  )
  select jsonb_build_object(
    'conn', jsonb_build_object('status', c.status, 'store', c.store_name, 'domain', c.store_domain, 'merchant', c.merchant_id,
             'connected_at', c.connected_at, 'disconnected_at', c.disconnected_at, 'expires_at', c.expires_at, 'scope', c.scope,
             'has_token', c.access_token is not null, 'import', c.import_state, 'initial_import_at', c.initial_import_at,
             'last_event_at', c.last_event_at, 'last_event_type', c.last_event_type, 'last_sync_at', c.last_sync_at, 'last_error', c.last_error),
    'total_orders', (select count(*) from o where not deleted_in_salla),
    'new_24h', (select count(*) from o where not deleted_in_salla and created_at_salla > now() - interval '24 hours'),
    'value', (select coalesce(sum(total), 0) from o where not deleted_in_salla and coalesce(status_slug, '') not in ('canceled', 'cancelled', 'refunded')),
    'value_all', (select coalesce(sum(total), 0) from o where not deleted_in_salla),
    'currency', (select currency from o where currency is not null limit 1),
    'deleted', (select count(*) from o where deleted_in_salla),
    'by_status', coalesce((select jsonb_agg(x order by (x->>'n')::int desc) from (select jsonb_build_object('slug', status_slug, 'name', max(status_name), 'n', count(*), 'value', coalesce(sum(total), 0)) x
                  from o where not deleted_in_salla group by status_slug) s), '[]'::jsonb),
    'by_payment', coalesce((select jsonb_agg(jsonb_build_object('k', payment_status, 'n', n)) from (select payment_status, count(*) n from o where not deleted_in_salla group by 1) s), '[]'::jsonb),
    'all_statuses', coalesce((select jsonb_agg(distinct jsonb_build_object('slug', status_slug, 'name', status_name)) from public.salla_orders where status_slug is not null), '[]'::jsonb),
    'latest', coalesce((select jsonb_agg(x) from (select jsonb_build_object('id', salla_id, 'ref', reference_id, 'at', created_at_salla, 'upd', updated_at_salla,
                 'status', status_name, 'slug', status_slug, 'pay', payment_status, 'method', payment_method, 'total', total, 'cur', currency,
                 'customer', customer->>'name', 'deleted', deleted_in_salla, 'synced', last_synced_at) x
               from o order by created_at_salla desc limit 15) s), '[]'::jsonb),
    'last_event', (select jsonb_build_object('at', received_at, 'event', event, 'status', status, 'order', order_id) from public.salla_events where status = 'processed' order by received_at desc limit 1),
    'events', coalesce((select jsonb_object_agg(event, jsonb_build_object('n', n, 'last', last)) from (select event, count(*) n, max(received_at) last from public.salla_events group by event) s), '{}'::jsonb),
    'failed_events', (select count(*) from public.salla_events where status = 'failed'),
    'open_problems', (select count(*) from public.salla_problems where resolved_at is null)
  ) into res;
  return res;
end $$;
revoke all on function public.salla_admin_overview(text, date, date, text, text) from public;
grant execute on function public.salla_admin_overview(text, date, date, text, text) to anon, authenticated;

-- full rows for the order table and the Excel export (same filters)
create or replace function public.salla_admin_orders(p_key text, p_from date, p_to date, p_status text default null, p_pay text default null, p_with_items boolean default false)
returns jsonb language plpgsql security definer set search_path = public stable set statement_timeout = '20s' as $$
begin
  if not public.admin_ok(p_key) then raise exception 'not authorized' using errcode = '42501'; end if;
  return coalesce((select jsonb_agg(x order by x->>'at' desc) from (
    select jsonb_build_object('id', o.salla_id, 'ref', o.reference_id, 'at', o.created_at_salla, 'upd', o.updated_at_salla, 'synced', o.last_synced_at,
      'status', o.status_name, 'slug', o.status_slug, 'pay', o.payment_status, 'method', o.payment_method, 'cur', o.currency,
      'sub', o.sub_total, 'disc', o.discount, 'ship', o.shipping, 'tax', o.tax, 'cod', o.cod_fee, 'total', o.total,
      'customer', o.customer, 'shipping', o.shipping_info, 'deleted', o.deleted_in_salla, 'source', o.first_source,
      'items', case when p_with_items then coalesce((select jsonb_agg(jsonb_build_object('id', i.item_id, 'pid', i.product_id, 'name', i.name, 'sku', i.sku,
                  'variant', i.variant, 'qty', i.quantity, 'price', i.unit_price, 'total', i.total, 'cur', i.currency) order by i.item_id)
                from public.salla_order_items i where i.order_id = o.salla_id), '[]'::jsonb) else null end) x
    from public.salla_orders o
    where (o.created_at_salla at time zone 'Asia/Riyadh')::date between p_from and p_to
      and (p_status is null or p_status = '' or o.status_slug = p_status)
      and (p_pay is null or p_pay = '' or o.payment_status = p_pay)) s), '[]'::jsonb);
end $$;
revoke all on function public.salla_admin_orders(text, date, date, text, text, boolean) from public;
grant execute on function public.salla_admin_orders(text, date, date, text, text, boolean) to anon, authenticated;

-- activity log, problems and recent events
create or replace function public.salla_admin_activity(p_key text, p_limit int default 100)
returns jsonb language plpgsql security definer set search_path = public stable as $$
begin
  if not public.admin_ok(p_key) then raise exception 'not authorized' using errcode = '42501'; end if;
  return jsonb_build_object(
    'log', coalesce((select jsonb_agg(to_jsonb(l) order by l.at desc) from (select * from public.salla_log order by at desc limit least(greatest(p_limit, 1), 500)) l), '[]'::jsonb),
    'problems', coalesce((select jsonb_agg(to_jsonb(p) order by p.resolved_at is not null, p.last_at desc) from (select * from public.salla_problems order by last_at desc limit 200) p), '[]'::jsonb),
    'events', coalesce((select jsonb_agg(jsonb_build_object('id', id, 'at', received_at, 'event', event, 'order', order_id, 'status', status,
                  'attempts', attempts, 'deliveries', deliveries, 'error', error, 'note', note) order by received_at desc)
                from (select * from public.salla_events order by received_at desc limit 60) e), '[]'::jsonb));
end $$;
revoke all on function public.salla_admin_activity(text, int) from public;
grant execute on function public.salla_admin_activity(text, int) to anon, authenticated;

create or replace function public.salla_admin_resolve(p_key text, p_id bigint)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.admin_ok(p_key) then raise exception 'not authorized' using errcode = '42501'; end if;
  update public.salla_problems set resolved_at = now() where id = p_id;
end $$;
revoke all on function public.salla_admin_resolve(text, bigint) from public;
grant execute on function public.salla_admin_resolve(text, bigint) to anon, authenticated;
