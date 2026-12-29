# SellPunch — Cloudflare-এ চালানো (Render থেকে সরানো)

একই Django অ্যাপ Cloudflare Containers-এ চলে। কোড একটাই; `main`-এ push করলে নিজে থেকে নতুন কোড যায়।
ডাটাবেস (Neon) আর ছবি (R2) আগের মতোই, তাই কোনো ডাটা সরাতে হয় না।

```
কাস্টমার ──► Cloudflare Worker (src/index.ts) ──► Django কন্টেইনার (../Dockerfile, gunicorn :8080)
                 │  /static/ Cloudflare cache থেকে              │
                 │  প্রতি ৫ মিনিটে জাগিয়ে রাখে (/healthz/,       └─► Neon Postgres, R2
                 │  ডাটাবেস ছোঁয় না — Neon-এর বিল বাড়ে না)
                 └  রোজ সকাল ১০টায় বাকির অটো-তাগাদা (/internal/cron/daily/)
```

| ফাইল | কাজ |
| --- | --- |
| `../Dockerfile` | Django ইমেজ: requirements, collectstatic, gunicorn |
| `wrangler.jsonc` | Worker, কন্টেইনারের সাইজ (`standard-1`), অঞ্চল (`APAC`), ঠিকানা, cron |
| `src/index.ts` | রিকোয়েস্ট কন্টেইনারে পাঠানো, Secrets → কন্টেইনারের env, static cache, জাগিয়ে রাখা, দৈনিক কাজ |
| `../deploy/container-start.sh` | কন্টেইনার চালু হওয়ার সময় আগে `migrate`, তারপর gunicorn |
| `build.sh` | ঐচ্ছিক — Build variables-এ `DATABASE_URL` দিলে deploy-এর আগেও `migrate` (দরকার নেই) |

কাজটা তিন ভাগে: **ক)** `cf.sellpunch.com`-এ চালু করা (Render-এ কোনো প্রভাব নেই) → **খ)** যাচাই →
**গ)** আসল ঠিকানা `sellpunch.com` আর সব দোকানের সাবডোমেইন Cloudflare-এ নেওয়া।

---

## ক) cf.sellpunch.com-এ চালু করা (৩০–৪০ মিনিট)

1. **Workers Paid চালু** — Cloudflare ড্যাশবোর্ড → Workers & Pages → Plans → **Workers Paid** ($৫/মাস)।
   Billing → Credits-এ Startup Program-এর ক্রেডিট দেখা যাচ্ছে কিনা মিলিয়ে নিন (খরচ সেখান থেকে যাবে)।

2. **রিপো যুক্ত করা** — Workers & Pages → **Create application** → **Import a repository** → GitHub → `Mdmunnaa/sohojsell`।
   - Project name: **`sellpunch`** (wrangler.jsonc-এর `name`-এর সাথে হুবহু মিলতে হবে)
   - Build command: **`bash build.sh`**
   - Deploy command: **`npx wrangler deploy`**
   - Advanced settings → Root directory: **`cloudflare`**
   - Build variables: **কিছু দেবেন না।** কন্টেইনার চালু হওয়ার সময় নিজেই migrate করে (`deploy/container-start.sh`)।
   - **Deploy** চাপুন। প্রথমবার ৫–১০ মিনিট লাগে। পরে Settings → Build → "Builds for non-production branches" বন্ধ রাখুন।

3. **Secrets দেওয়া** — Worker `sellpunch` → Settings → **Variables and Secrets** → Add → Type: **Secret**।
   Render → sohojsell → Environment থেকে এগুলো **হুবহু একই নাম আর একই মানে** কপি করুন:

   | অবশ্যই | থাকলে |
   | --- | --- |
   | `SECRET_KEY` (একই মান — নাহলে সবাই লগআউট হয়ে যাবে) | `FACEBOOK_APP_SECRET`, `FACEBOOK_LOGIN_CONFIG_ID`, `FACEBOOK_WEBHOOK_VERIFY_TOKEN`, `FACEBOOK_PAGE_URL` |
   | `DATABASE_URL` | `SUPPORT_PHONE`, `SUPPORT_EMAIL`, `SUPPORT_WHATSAPP`, `ADMIN_ALERT_PHONE` |
   | `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_DOMAIN` | `BUSINESS_LEGAL_NAME`, `BUSINESS_ADDRESS`, `SITE_NAME`, `SITE_NAME_BN` |
   | `STORE_BASE_DOMAIN` (= `sellpunch.com`), `SITE_URL` (= `https://sellpunch.com`) | `PAYSTATION_MERCHANT_ID`, `PAYSTATION_PASSWORD`, `PAYSTATION_ENVIRONMENT`, `PAYSTATION_TEST_SHOPS`, `STOREFRONT_PAYMENT_FEE_PERCENT` |
   | `SMS_GATEWAY_CLIENT_ID`, `SMS_GATEWAY_API_KEY` | `STEADFAST_BASE_URL`, `PATHAO_BASE_URL`, `REDX_BASE_URL`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ZONE_ID`, `CUSTOM_DOMAIN_TARGET`, `DOMAIN_PROXY_SECRET` |

   **নতুন একটা:** `CRON_SECRET` = যেকোনো ৪০ অক্ষরের এলোমেলো লেখা (পাসওয়ার্ড জেনারেটর দিয়ে বানান)। এটা দিয়ে রোজ বাকির অটো-তাগাদা চলে।

   **দেবেন না:** `DEBUG`, `PRIMARY_HOST`, `KEEP_WARM`, `PORT`, `WEB_CONCURRENCY`, `PYTHON_VERSION`, `DJANGO_SUPERUSER_*`, `RENDER…`।

   সব দেওয়ার পর নিচের **Deploy** চাপুন। Secrets বদলালে Worker নিজে থেকে নতুন Secrets নিয়ে নতুন কন্টেইনার চালু করে
   (পুরনোটা ১৫ মিনিটে ঘুমায়) — আলাদা করে Redeploy লাগে না।

4. ২–৩ মিনিট পর **https://cf.sellpunch.com** খুলুন। প্রথমবার Cloudflare সার্ভার বানাতে কয়েক মিনিট নেয়;
   "There is no Container instance available" দেখালে একটু পরে আবার দেখুন।

## খ) যাচাই (১৫–২০ মিনিট) — সব cf.sellpunch.com-এ

ডাটাবেস একই, তাই এখানে যা করবেন Render-এও দেখা যাবে (আর উল্টোটাও)।

- [ ] নিজের অ্যাকাউন্টে লগইন, ড্যাশবোর্ড খোলে
- [ ] একটা প্রোডাক্ট ছবিসহ যোগ/এডিট (ছবি R2-তে যায়)
- [ ] POS-এ একটা বিক্রি, রসিদ প্রিন্ট পাতা
- [ ] SMS প্যানেল থেকে নিজের নম্বরে **একটা টেস্ট SMS** — যায় কিনা দেখুন (SMS Gateway BD সার্ভারের IP আটকায় কিনা, এটাই একমাত্র উপায় জানার)
- [ ] রিপোর্ট, বাকির খাতা, অর্ডার লিস্ট খোলে
- [ ] পেজ খোলার গতি Render-এর চেয়ে ভালো কিনা
- লগ: Workers & Pages → sellpunch → **Logs** (Worker) আর Containers → sellpunch → **Logs** (Django)

দোকানের ওয়েবসাইট (`demo.sellpunch.com` ইত্যাদি) এই ধাপে এখনো Render থেকে আসে — ওটা ধাপ গ-এর পর যাচাই।
Facebook কানেক্ট আর PayStation পেমেন্টও ধাপ গ-এর পর (ওগুলোতে sellpunch.com ঠিকানা নিবন্ধিত)।

## গ) আসল ঠিকানায় নেওয়া (sellpunch.com + সব দোকানের সাবডোমেইন) — ১৫ মিনিট, প্রায় শূন্য ডাউনটাইম

1. **কোড (আমি করব):** `wrangler.jsonc`-এ routes আর `PRIMARY_HOST` বদল —
   ```jsonc
   "routes": [
     { "pattern": "cf.sellpunch.com", "custom_domain": true },
     { "pattern": "sellpunch.com/*", "zone_name": "sellpunch.com" },
     { "pattern": "www.sellpunch.com/*", "zone_name": "sellpunch.com" },
     { "pattern": "*.sellpunch.com/*", "zone_name": "sellpunch.com" }
   ],
   ...
   "PRIMARY_HOST": "sellpunch.com",
   ```
   এরপর Worker নিজে থেকে: `www.sellpunch.com` আর `cf.sellpunch.com` → `sellpunch.com`-এ পাঠায় (Google-এ এক কপি),
   আর ছবির ডোমেইন (`R2_PUBLIC_DOMAIN`, যেমন media.sellpunch.com) Django-তে না পাঠিয়ে সরাসরি R2-তে দেয়।
   অন্য কোনো সাবডোমেইন Django-র না হলে Secrets-এ `PASS_THROUGH_HOSTS` = কমা দিয়ে ঠিকানাগুলো।
2. **আপনি, deploy শেষ হওয়ার আগেই:**
   - Render → sohojsell → Settings → **Auto-Deploy: Off** — Render এখন থেকে শুধু ব্যাকআপ, নতুন কোড নেবে না
3. **DNS-এ সুইচ:** Cloudflare → sellpunch.com → **DNS → Records**। `sellpunch.com`, `www`, `*` — এই তিনটা রেকর্ডের
   Proxy status **Proxied (কমলা মেঘ)** করুন। কমলা হওয়ার সাথে সাথে ট্রাফিক Cloudflare-এ যায়।
   (আগে থেকেই কমলা থাকলে কিছু করতে হবে না — deploy শেষ হলেই সুইচ হয়ে যায়।)
4. **যাচাই:** sellpunch.com, sellpunch.com/en/, demo.sellpunch.com, একটা দোকানে অর্ডার, অর্ডার ট্র্যাকিং,
   PayStation-এ ছোট একটা টেস্ট পেমেন্ট, Facebook কানেক্ট পাতা।

**কিছু গোলমাল হলে (১ মিনিটে Render-এ ফেরা):**
- রেকর্ডগুলো আগে ধূসর (DNS only) ছিল → আবার **DNS only** করে দিন।
- আগে থেকেই কমলা ছিল → Worker sellpunch → Settings → **Domains & Routes** থেকে `sellpunch.com/*`, `www…` আর `*.sellpunch.com/*` মুছুন (Cloudflare for SaaS চালু থাকলে `*/*`-ও)।

**৭ দিন পর** সব ঠিক থাকলে Render → sohojsell → Settings → **Suspend**। তার আগে Master HQ-তে দেখুন কোনো দোকান
নিজের ডোমেইন (www.yourshop.com) চালাচ্ছে কিনা — চালালে নিচের "Premium-এর নিজের ডোমেইন" আগে করতে হবে।

Render-এর build.sh যা করত, Cloudflare-এ কোথায় হয়:
- ডেমো দোকান আবার সাজানো (`seed_demo`) → কেউ `/demo/` খুললে পুরনো হলে নিজে থেকে সাজায়
- পুরনো ছবি ছোট করা (`optimize_images`) → রোজ সকাল ১০টার কাজে (`/internal/cron/daily/`)
- `migrate` → কন্টেইনার চালু হওয়ার সময় (`deploy/container-start.sh`)
- ব্যাকআপ → আগের মতোই GitHub Actions (সার্ভারের উপর নির্ভর করে না)

## "Container suddenly disconnected" / "সংযোগ এক মুহূর্তের জন্য কেটে গিয়েছিল"
কন্টেইনার নতুন করে চালু হওয়ার মুহূর্তে (নতুন deploy, Secret বদল, Cloudflare নিজে সার্ভার বদলালে) যে রিকোয়েস্ট মাঝপথে
থাকে, সেটা এই ভুল পায়। এখন `src/retry.ts`:
- পাতা খোলা (GET/HEAD): Worker নিজে ৩ বার পর্যন্ত আবার চেষ্টা করে (প্রায় ৪ সেকেন্ড) — সাধারণত কেউ টেরই পান না।
  তাতেও না হলে বাংলায় বুঝিয়ে বলা পাতা, নিজে থেকে ৫ সেকেন্ড পর আবার খোলে।
- ফর্ম পাঠানো (POST): দুবার সেভ/অর্ডার না হতে আবার পাঠায় না — পাতায় লেখা থাকে "হয়েছে কিনা দেখে তারপর আবার করুন"।
- POS-এর বিক্রি জমা: `{"success": false}` আর 503 — POS বিক্রিটা ফোনে রেখে পরে নিজে পাঠায়, দুবার হয় না।

কতবার, কোন পাতায়, আর কন্টেইনার কেন বন্ধ হয়েছিল দেখতে: Workers & Pages → `sellpunch` → **Observability** → Events-এ খুঁজুন
`container_disconnected` (কোন ঠিকানা, আবার চেষ্টা হয়েছে কিনা), `container_retry_ok` (আবার চেষ্টায় ঠিক হয়েছে),
`container_stopped` (`exitCode` 137 = মেমরি ফুরিয়ে বা জোর করে বন্ধ — বারবার হলে `instance_type` বড় করুন; 0/143 = deploy বা
স্বাভাবিক বদল)। deploy-এর সময় ছাড়াও ঘনঘন `container_stopped` দেখালে সেটা আসল সমস্যা।

লগে Cloudflare-এর নিজের এই লেখাগুলোও আসে — এগুলো একা থাকলে কাস্টমারের সমস্যা না:

| লেখা | মানে |
| --- | --- |
| `Runtime signalled the container to exit due to a new version rollout` | নতুন deploy — প্রতিটা push-এ একবার |
| `Durable Object reset because its code was updated` | একই, deploy-এর সময় |
| `Connection closed: this Durable Object instance is no longer active` | Cloudflare নিয়ন্ত্রক অংশটা অন্য সার্ভারে সরিয়েছে (কয়েক ঘণ্টায় একবার); কন্টেইনার লাইব্রেরির ভেতরের কাজ থেমেছে, পরের রিকোয়েস্টে নিজে ঠিক হয় |
| `Container connectivity was lost` | কন্টেইনারের সাথে Cloudflare-এর সংযোগ গেছে — পরের রিকোয়েস্টে নতুন করে চালু হয় |
| তারিখ লেখা (`Tue Nov 17 2026 …`) এরর | ওপরের যেকোনোটার সাথে একই সময়ে লাইব্রেরির alarm বন্ধ হওয়া |

আসল প্রশ্ন একটাই: কাস্টমার ভুল দেখেছেন কিনা — সেটা `container_disconnected` (`retry: false` মানে মানুষ বুঝিয়ে বলা পাতা দেখেছেন)।

## খরচ

`standard-1` (১/২ vCPU, 4 GiB) সারাক্ষণ চালু: মোটামুটি মাসে $৩০–৩৫ (Workers Paid-সহ), Startup ক্রেডিট থেকে কাটে।
`instance_type` `"basic"` করলে মোটামুটি $১৩, তবে ধীর। `KEEP_WARM` `"false"` করলে অলস সময়ে ঘুমায়, খরচ কমে,
কিন্তু ঘুম থেকে ওঠার সময় প্রথম কাস্টমারকে কয়েক সেকেন্ড অপেক্ষা করতে হয়।
একদিন পর Billing → Credits-এ "Credit consumed" বাড়লে বুঝবেন খরচ ক্রেডিট থেকে যাচ্ছে।

## অঞ্চল

কন্টেইনার চলে `APAC`-এ। Neon-এর DATABASE_URL-এর হোস্টে `ap-southeast-1` (সিঙ্গাপুর) থাকলে ঠিক আছে।
অন্য অঞ্চল হলে প্রতিটা পেইজ ধীর হবে — তখন Neon প্রজেক্ট সিঙ্গাপুরে নেওয়ার কথা ভাবতে হবে।

## Premium-এর নিজের ডোমেইন (www.yourshop.com) — Cloudflare for SaaS

> **এখন চালু (২৯ ডিসেম্বর ২০২৬ থেকে):** Cloudflare for SaaS (কেস 02508745-এ চালু করেছে)। `wrangler.jsonc`-এ `CUSTOM_DOMAIN_MODE=cloudflare`, `CLOUDFLARE_ZONE_ID` আর `*/*` route; Secret `CLOUDFLARE_API_TOKEN` ড্যাশবোর্ডে। `shops.sellpunch.com` = `AAAA 100::` Proxied, আর সেটাই Fallback origin। Lightsail সার্ভারটা ব্যাকআপ হিসেবে চালু রাখা — ফিরতে হলে `CUSTOM_DOMAIN_MODE` = `proxy` আর `shops`-এর রেকর্ড আবার `A 13.250.194.142`, DNS only।

সেলার ওয়েবসাইট → **নিজের ডোমেইন** ট্যাবে ডোমেইন লিখলেই Django সেটা Cloudflare-এ "custom hostname" হিসেবে যোগ করে
(`store/domains.py`)। সেলার নিজের DNS-এ `CNAME www → shops.sellpunch.com` দিলে Cloudflare মিলিয়ে নেয় আর SSL বসায়,
সাধারণত কয়েক মিনিটে চালু। ডোমেইন সরালে/বদলালে/দোকান মুছলে Cloudflare থেকেও মোছে। রোজ সকাল ১০টায় সব ডোমেইন
আবার মিলিয়ে দেখে — নতুন চালু হলে বা DNS সরে গেলে সেলার SMS পান। ১০০টা ডোমেইন পর্যন্ত ফ্রি, তারপর প্রতিটা মাসে $0.10।
Free প্ল্যানের zone-এও চলে, আলাদা করে চালু করাতে হয় না।

**একবারের সেটআপ (আপনি, Cloudflare ড্যাশবোর্ডে, ১০ মিনিট):**

1. **CNAME-এর ঠিকানা:** sellpunch.com → **DNS → Records → Add record** —
   Type `AAAA`, Name `shops`, IPv6 `100::`, Proxy **Proxied (কমলা)**। (কোনো সার্ভার লাগে না; Worker-ই উত্তর দেয়।)
2. **Fallback origin:** sellpunch.com → **SSL/TLS → Custom Hostnames** → Fallback Origin-এ `shops.sellpunch.com` →
   **Add Fallback Origin**। কয়েক মিনিটে Status **Active** হবে। (প্রথমবার পাতাটা খুললে Cloudflare for SaaS চালু করতে
   বলতে পারে — চালু করুন। বিলিং-এ কার্ড চাইলে দিন; ১০০টা পর্যন্ত টাকা কাটে না।)
3. **API টোকেন:** ডানদিকে উপরে প্রোফাইল → **My Profile → API Tokens → Create Token → Create Custom Token** —
   - Permissions: `Zone` → `SSL and Certificates` → `Edit`
   - Zone Resources: `Include` → `Specific zone` → `sellpunch.com`
   - তৈরি করে টোকেনটা কপি করুন (একবারই দেখায়)।
4. **Zone ID:** sellpunch.com → **Overview** পাতার ডানদিকে নিচে **Zone ID** কপি করুন।
5. **Secrets:** Workers & Pages → sellpunch → Settings → **Variables and Secrets** —
   `CLOUDFLARE_API_TOKEN` = ধাপ ৩-এর টোকেন (Secret), `CLOUDFLARE_ZONE_ID` = ধাপ ৪-এর আইডি।
   (`CUSTOM_DOMAIN_TARGET` না দিলে `shops.sellpunch.com` ধরে নেয়।)
6. **Route:** `wrangler.jsonc`-এর `routes`-এ `{ "pattern": "*/*", "zone_name": "sellpunch.com" }` যোগ করে push করুন
   (SaaS চালুর আগে Cloudflare এটা মানে না, তাই এখন নেই)। Worker → Settings → Domains & Routes-এ `*/*` দেখা গেলে ঠিক আছে।

**যাচাই:** নিজের একটা ডোমেইনে (বা সাবডোমেইনে, যেমন `test.আপনারডোমেইন.com`) `CNAME → shops.sellpunch.com` দিন,
একটা Premium/ট্রায়াল দোকানে সেটা লিখে সেভ করুন, কয়েক মিনিট পর "যাচাই করুন"। চালু হলে সেই ঠিকানায় দোকান খুলবে,
আর `দোকান.sellpunch.com` খুললে নিজে থেকে নতুন ঠিকানায় চলে যাবে। Cloudflare → SSL/TLS → Custom Hostnames-এ
হোস্টনেমটা Active দেখাবে।

টোকেন না দিলে (লোকাল/Render) পুরনো নিয়মে চলে: DNS মিললে HQ-তে "চালুর অপেক্ষায়" দেখায়, মালিক হাতে SSL বসিয়ে "চালু" চাপেন।

**Cloudflare for SaaS না পেলে — AWS Lightsail:** একই কাজ একটা ছোট Caddy সার্ভার দিয়ে (`../deploy/edge/README.md`)।
Worker-এ Secret `DOMAIN_PROXY_SECRET` দিলেই Worker সেই সার্ভারের রিকোয়েস্ট মানে (`src/edge.ts`) আর Django সেই পথে চলে;
তখন `shops`-এর রেকর্ড উপরের `AAAA 100::`-এর বদলে Lightsail-এর IP-তে `A`, DNS only। সেলারদের কিছু বদলাতে হয় না।

## লোকালি পরীক্ষা

```bash
cd cloudflare && npm install
npm run types && npm run check     # TypeScript + wrangler dry-run (Docker লাগে না)
```
