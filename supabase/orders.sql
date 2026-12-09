-- ============================================================================
-- Raghad Outlet — private orders table for the admin «الطلبات» page
-- (run once in Supabase → SQL Editor; safe to run again). Needs analytics.sql first (admin_ok).
-- Nobody can read or write the table directly. The admin page uses the three functions below,
-- and each one checks the private admin key first. No customer data is stored in this repository.
-- ============================================================================
create table if not exists public.orders (
  id          uuid primary key default gen_random_uuid(),
  customer    text not null default '',
  phone       text not null default '',
  details     text not null default '',
  item        text not null default '',
  price       numeric(12,2),
  pay         text not null default 'غير محدد' check (pay in ('عربون','أقساط','كامل','غير محدد')),
  created_at  timestamptz not null default now(),   -- original order date (never changed by edits)
  updated_at  timestamptz not null default now(),
  src_ref     text unique                            -- set only for rows moved in from an earlier list, so they can't be added twice
);
alter table public.orders add column if not exists order_no text not null default '';
alter table public.orders add column if not exists kind text not null default 'regular';   -- regular | makeup (makeup orders show only in طلبات الميكب)
alter table public.orders add column if not exists status text not null default '';   -- makeup tab only: '' | تم الطلب | تم الشحن
alter table public.orders add column if not exists ordered boolean not null default false;   -- makeup tab check mark «تم الطلب»
alter table public.orders add column if not exists shipped boolean not null default false;   -- makeup tab check mark «تم الشحن»
alter table public.orders enable row level security;
revoke all on public.orders from anon, authenticated;

create or replace function public.admin_orders(p_key text)
returns setof public.orders language plpgsql security definer set search_path = public stable as $$
begin
  if not public.admin_ok(p_key) then raise exception 'not authorized' using errcode = '42501'; end if;
  return query select * from public.orders order by created_at, id;
end $$;

-- insert (no id) or update (with id). created_at is kept as it was; it is only set when a row is first made.
create or replace function public.admin_order_save(p_key text, p_row jsonb)
returns public.orders language plpgsql security definer set search_path = public as $$
declare r public.orders; v_pay text := coalesce(nullif(p_row->>'pay',''), 'غير محدد');
        v_kind text := case when p_row->>'kind' = 'makeup' then 'makeup' else 'regular' end;
begin
  if not public.admin_ok(p_key) then raise exception 'not authorized' using errcode = '42501'; end if;
  if v_pay not in ('عربون','أقساط','كامل','غير محدد') then v_pay := 'غير محدد'; end if;
  if coalesce(p_row->>'id','') = '' then
    insert into public.orders (kind, order_no, customer, phone, details, item, price, pay)
    values (v_kind, left(coalesce(p_row->>'order_no',''),60), left(coalesce(p_row->>'customer',''),200), left(coalesce(p_row->>'phone',''),40), left(coalesce(p_row->>'details',''),2000),
            left(coalesce(p_row->>'item',''),300), nullif(p_row->>'price','')::numeric, v_pay)
    returning * into r;
  else
    update public.orders set
      order_no = left(coalesce(p_row->>'order_no', order_no),60),
      kind = case when p_row ? 'kind' then v_kind else kind end,
      status = case when p_row->>'status' in ('','تم الطلب','تم الشحن') then p_row->>'status' else status end,
      ordered = case when p_row ? 'ordered' then coalesce((p_row->>'ordered')::boolean, false) else ordered end,
      shipped = case when p_row ? 'shipped' then coalesce((p_row->>'shipped')::boolean, false) else shipped end,
      customer = left(coalesce(p_row->>'customer', customer),200), phone = left(coalesce(p_row->>'phone', phone),40),
      details = left(coalesce(p_row->>'details', details),2000), item = left(coalesce(p_row->>'item', item),300),
      price = case when p_row ? 'price' then nullif(p_row->>'price','')::numeric else price end,
      pay = case when p_row ? 'pay' then v_pay else pay end, updated_at = now()
    where id = (p_row->>'id')::uuid returning * into r;
  end if;
  return r;
end $$;

create or replace function public.admin_order_delete(p_key text, p_id uuid)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.admin_ok(p_key) then raise exception 'not authorized' using errcode = '42501'; end if;
  delete from public.orders where id = p_id;
end $$;

revoke all on function public.admin_orders(text) from public;
revoke all on function public.admin_order_save(text, jsonb) from public;
revoke all on function public.admin_order_delete(text, uuid) from public;
grant execute on function public.admin_orders(text) to anon, authenticated;
grant execute on function public.admin_order_save(text, jsonb) to anon, authenticated;
grant execute on function public.admin_order_delete(text, uuid) to anon, authenticated;
