# ربط طلبات سلة — دليل الإعداد (مرة واحدة)
# Salla orders — one-time setup

بعد هذه الخطوات: تضغطين «ربط سلة» في الإدارة ← تُستورد طلبات آخر شهرين ← وبعدها تتحدّث الطلبات تلقائياً كلما أرسلت سلة إشعاراً. لا يوجد أي فحص مجدول.

Links used below:

| What | Value |
|---|---|
| Callback URL (OAuth redirect) | `https://qhuerltbkvihmqzsphpv.supabase.co/functions/v1/salla/callback` |
| Webhook URL | `https://qhuerltbkvihmqzsphpv.supabase.co/functions/v1/salla/webhook` |
| Admin page | `https://raghad-outlet.pages.dev/#admin-salla` |

---

## ١) قاعدة البيانات (Supabase)
Supabase → SQL Editor → الصقي محتوى الملف `supabase/salla.sql` كاملاً → Run.
آمن لو شغّلتيه أكثر من مرة. يحتاج أن يكون `analytics.sql` قد شُغّل من قبل (وهو مشغّل).

## ٢) تطبيق سلة (Salla Partners Portal)
1. ادخلي https://portal.salla.partners ← My Apps ← Create App (تطبيق خاص لمتجرك / Private).
2. **App Settings / OAuth mode:** اختاري **Custom Mode** وضعي رابط الرجوع (Callback URL) أعلاه بالضبط.
3. **App Scope (الصلاحيات):** فعّلي **Orders → Read only** فقط (`orders.read`).
   لا تفعّلي أي صلاحية كتابة. `exports.read` غير مطلوبة (التصدير إلى Excel يتم داخل الموقع).
4. **Webhooks / Notifications:**
   - Webhook URL: رابط الإشعارات أعلاه.
   - Security strategy: **Signature** — وانسخي **Webhook Secret**.
   - Store Events — أضيفي أحداث الطلبات:
     `order.created`, `order.updated`, `order.status.updated`, `order.payment.updated`, `order.products.updated`,
     `order.total.price.updated`, `order.shipping.address.updated`, `order.cancelled`, `order.refunded`, `order.deleted`,
     `order.shipment.created` (اختياري لرقم التتبع)، و `app.store.authorize` و `app.uninstalled` إن ظهرت.
   - ⚠️ إذا طلبت البوابة تفعيل صلاحية **Webhooks** حتى تقبل الأحداث، أخبريني قبل تفعيلها: هي تسمح فقط بإدارة الإشعارات وليس بتعديل الطلبات، لكنك طلبتِ صلاحيات قراءة فقط.
5. انسخي **Client ID** و **Client Secret**.
6. ثبّتي التطبيق على متجر RAGHAD OUTLET (زر Install / رابط التثبيت في البوابة).

## ٣) المفاتيح السرية (Supabase — لا تُكتب في GitHub أبداً)
Supabase → Edge Functions → Secrets → أضيفي:

| Name | Value |
|---|---|
| `SALLA_CLIENT_ID` | Client ID |
| `SALLA_CLIENT_SECRET` | Client Secret |
| `SALLA_WEBHOOK_SECRET` | Webhook Secret |

## ٤) نشر خدمة سلة (Edge Function «salla»)
طريقة A (الأسهل لو عندك رمز Supabase في GitHub):
GitHub → Settings → Secrets → Actions → أضيفي `SUPABASE_ACCESS_TOKEN` (من supabase.com → Account → Access Tokens)،
ثم Actions → **Deploy Salla backend** → Run workflow. (يعمل فقط عند الضغط عليه — ليس مجدولاً.)

طريقة B (من لوحة Supabase): Edge Functions → Deploy a new function → Via Editor → الاسم `salla` →
الصقي محتوى `supabase/functions/salla/index.ts` → Deploy، ثم في إعدادات الدالة أطفئي **Verify JWT** (لأن سلة لا تملك تسجيل دخول Supabase؛ الدالة تتحقق بنفسها من توقيع سلة ومن رمز الإدارة).

## ٥) الربط
افتحي الموقع ← الإدارة ← **طلبات سلة** ← **ربط سلة** ← وافقي في سلة.
ترجعين للصفحة تلقائياً ويبدأ استيراد طلبات آخر شهرين (من اليوم إلى قبل شهرين ميلاديين بتوقيت السعودية، كل الصفحات، بدون تكرار).

## ٦) التحقق
- الصفحة تعرض تقدّم الاستيراد ثم عدد الطلبات.
- اعملي طلب تجربة (أو غيّري حالة طلب) في سلة ← يظهر خلال ثوانٍ في الصفحة وفي «سجل نشاط الطلبات».
- جدول «الإشعارات المطلوبة من سلة» يبيّن آخر وصول لكل حدث.

---

### How it works (technical)
- **Read-only:** the function only sends `GET` requests to `api.salla.dev` (`sallaGet`). Tokens are stored in `salla_conn` (row level security, no policies; never returned to the browser).
- **Initial import:** `GET /orders?from_date&to_date&page=N` for every page in sequence (until `pagination.totalPages`), then `GET /orders/{id}` + `GET /orders/items?order_id=` for each order. Orders are keyed by Salla's order id → no duplicates. Long imports continue in a fresh function run (continuation, not a schedule).
- **Live updates:** Salla webhook → `X-Salla-Signature` = HMAC-SHA256(body, secret) is checked → the raw event is saved (`salla_events`, unique body hash → a repeated delivery is not processed twice) → the latest order is read from Salla (falls back to the signed event payload if the API can't be reached) → saved → logged in `salla_log` → the open admin page is told to refresh (Supabase Realtime broadcast with no order data).
- **Failures:** a failed event answers HTTP 500 so Salla re-sends it (Salla: 3 tries, ~5 minutes apart), and it is listed in **Problems & Fixes** with a **Retry** button. Failed imports are listed there too; **Sync Now** re-reads the two-month range by hand.
- **No cron / no polling anywhere.**
