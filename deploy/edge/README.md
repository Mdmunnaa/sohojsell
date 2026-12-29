# সেলারদের নিজের ডোমেইন — AWS Lightsail (Cloudflare for SaaS-এর বিকল্প)

> **২৯ ডিসেম্বর ২০২৬ থেকে এটা ব্যাকআপ:** Cloudflare for SaaS চালু হয়েছে, সেলারদের ডোমেইন এখন সেখানে (`../../cloudflare/README.md`)। সার্ভারটা চালু রাখা আছে, দরকার হলে সেখানকার "ফিরতে হলে" ধাপে আবার এই পথে আনা যায়।

**কেন:** সেলারের নিজের ডোমেইনে (www.rahimfashion.com) দোকান চালাতে SSL লাগে। Cloudflare for SaaS চালু থাকলে Cloudflare
নিজে সেটা দেয় (`store/domains.py`-এর "cloudflare" পথ)। সেটা না পেলে, বা বন্ধ হলে, এই ছোট সার্ভারটা একই কাজ করে।
Edumi-তে স্কুলের ডোমেইন যেভাবে চলে, এটাও সেভাবে: Caddy প্রথম ভিজিটে নিজে Let's Encrypt থেকে সার্টিফিকেট আনে।

```
কাস্টমার ──► www.rahimfashion.com ──(CNAME, DNS only)──► shops.sellpunch.com = Lightsail-এর IP
                                                              │  Caddy: SSL এখানে (deploy/edge/Caddyfile)
                                                              ▼
                     https://sellpunch.com  ◄── X-SP-Host: www.rahimfashion.com, X-SP-Proxy-Key: চাবি
                     Cloudflare Worker (cloudflare/src/edge.ts) — চাবি মিললে ঠিকানা বদলে কন্টেইনারে
                                                              ▼
                     Django — store/middleware.py ঠিক আগের মতোই দোকানটা খোলে
```

- নতুন ডোমেইনের সার্টিফিকেট আনার আগে Caddy জিজ্ঞেস করে `https://sellpunch.com/internal/domains/ask/` — শুধু কোনো দোকানে
  লাগানো ডোমেইনে হ্যাঁ। তাই কেউ অন্য ডোমেইন এই সার্ভারে পয়েন্ট করে সার্টিফিকেট নিতে পারে না।
- সেলার "যাচাই করুন" চাপলে Django DNS মিলিয়ে নিজেই `https://ডোমেইন/` খুলে দেখে; খুললে সাথে সাথে চালু (HQ-তে কিছু করতে হয় না)।
- খালি ডোমেইনে (rahimfashion.com) CNAME হয় না, তাই সেখানে সেলার এই সার্ভারের IP-তে **A রেকর্ড** দেন — ট্যাবে নিজেই দেখায়।
- প্রতিদিন সকাল ১০টার cron সব ডোমেইন আবার দেখে; এই সার্ভার বন্ধ থাকলে সেদিন কিছু বদলায় না (কাউকে ভুল SMS যায় না)।
- একবার চালু হলে Caddy নিজেই ৯০ দিন পরপর সার্টিফিকেট নবায়ন করে, Ubuntu নিজেই নিরাপত্তার আপডেট বসায়।

**খরচ:** Lightsail-এর সবচেয়ে ছোট প্ল্যান ($৫/মাস, 512 MB) যথেষ্ট — Caddy শুধু ট্রাফিক পার করে, ছবি আসে R2 থেকে সরাসরি।
Edumi-র AWS অ্যাকাউন্টেই বানালে ক্রেডিট থেকে কাটে।

**সময়:** ২০–৩০ মিনিট। সব কাজ ব্রাউজার থেকে।

> 🔴 চাবির (`DOMAIN_PROXY_SECRET`) স্ক্রিনশট কাউকে দেবেন না।

---

## ধাপ ১ — সার্ভার বানানো (launch script সহ)

1. AWS → **Lightsail** → **Create instance**।
2. **Location:** Singapore (ap-southeast-1) — বা Edumi যেখানে আছে।
3. **Platform:** Linux → **Blueprint:** OS Only → **Ubuntu 24.04 LTS**।
4. **Advanced settings → Add launch script**-এ এটুকু পেস্ট করুন (রিপো public, তাই সার্ভার নিজেই `setup.sh` নামিয়ে চালায়;
   কিছু বদলাতে হবে না — চাবি সার্ভার নিজে বানায়):
   ```
   #!/bin/bash
   curl -fsSL https://raw.githubusercontent.com/Mdmunnaa/sohojsell/main/deploy/edge/setup.sh -o /root/sellpunch-edge-setup.sh && bash /root/sellpunch-edge-setup.sh
   ```
5. **Plan:** public IPv4 সহ **$5** (512 MB)। **Name:** `sellpunch-domains` → **Create instance**।

প্রথম চালুতে স্ক্রিপ্ট নিজে চলে (৩–৫ মিনিট): Caddy বসানো, সেটিং, `sellpunch-edge` কমান্ড।

## ধাপ ২ — স্থায়ী IP আর ফায়ারওয়াল

1. **Networking** → **Create static IP** → `sellpunch-domains`-এ attach, নাম `sellpunch-domains-ip`। IP-টা লিখে রাখুন।
2. instance → **Networking** → **Firewall** → **Add rule** → **HTTPS (443)**, Source: Any। (22 আর 80 আগে থেকেই থাকে।)
   IPv4 আর IPv6 আলাদা তালিকা দেখালে দুটোতেই।

## ধাপ ৩ — চাবিটা নেওয়া

instance → **Connect using SSH** → টাইপ করুন:

```
sudo sellpunch-edge key
```

৬৪ অক্ষরের একটা লেখা আসবে — মাউস দিয়ে সিলেক্ট করে **Copy from terminal**।

> `sellpunch-edge: command not found` এলে স্ক্রিপ্ট এখনো চলছে বা চলেনি: `cloud-init status` (`done` হওয়া পর্যন্ত অপেক্ষা),
> তারপর `sudo tail -n 30 /var/log/cloud-init-output.log`। launch script ছাড়া বানালে উপরের `curl ... && bash ...` লাইনটা
> `sudo` দিয়ে নিজে চালান। আবার চালালেও ক্ষতি নেই — আগের চাবিই থাকে।

## ধাপ ৪ — Cloudflare Worker-এ চাবি

Workers & Pages → `sellpunch` → Settings → **Variables and Secrets** → Add:

| নাম | Type | মান |
| --- | --- | --- |
| `DOMAIN_PROXY_SECRET` | Secret | ধাপ ৩-এর চাবি, হুবহু |
| `CUSTOM_DOMAIN_IP` | Text | ধাপ ২-এর static IP (ঐচ্ছিক, দিলে ভালো — খালি ডোমেইনের A রেকর্ডে এটাই দেখায়) |

**Deploy** চাপুন। চাবি পেলেই Worker Caddy-র রিকোয়েস্ট মানতে শুরু করে, আর Django "Lightsail" পথে চলে যায় (একই Secret
কন্টেইনারেও যায়)।

## ধাপ ৫ — shops.sellpunch.com এই সার্ভারে

Cloudflare → sellpunch.com → **DNS** → `shops` নামের রেকর্ড (না থাকলে নতুন):

| Type | Name | IPv4 | Proxy |
| --- | --- | --- | --- |
| A | `shops` | ধাপ ২-এর static IP | **DNS only** (ধূসর মেঘ) |

আগে `shops`-এর CNAME বা কমলা মেঘ থাকলে এডিট করে এভাবে করুন। সেলারদের কিছু বদলাতে হয় না — তাদের CNAME আগে থেকেই
`shops.sellpunch.com`-এ।

## ধাপ ৬ — যাচাই

SSH-এ:

```
sudo sellpunch-edge status
```

`DNS ... (points here)` আর `https://shops.sellpunch.com/healthz on this server: OK` দেখালে সব ঠিক। DNS বদলানোর পর
`NOT YET` দেখালে ৫ মিনিট পর আবার দেখুন; তবুও না হলে `sudo systemctl restart caddy`।

একটা আসল ডোমেইন দিয়ে পরীক্ষা (দোকানে লাগানো থাকতে হবে):

```
sudo sellpunch-edge check www.rahimfashion.com
```

প্রথম লাইনে `HTTP 200`, পরে `x-sp-edge: 1` এলে পুরো পথ কাজ করছে। তারপর সেলারের ড্যাশবোর্ডে "যাচাই করুন"।

---

## সার্ভারের সেটিং হালনাগাদ

রিপোতে `Caddyfile`/`setup.sh` বদলালে (দুটো একসাথে) push করে সার্ভারে ধাপ ১-এর `curl ... && bash ...` লাইনটা `sudo` দিয়ে
আবার চালান। চাবি একই থাকে, Caddy নতুন সেটিং নেয়, চালু সার্টিফিকেটগুলোও থাকে।

## পরে Cloudflare for SaaS চালু হলে

দুটো একসাথে দেওয়া থাকলে Lightsail-ই চলে, তাই আগেভাগে Cloudflare-এর টোকেন বসিয়ে রাখলেও কিছু ভাঙে না। বদলানোর দিন:

1. Cloudflare-এ Custom Hostnames-এর fallback origin ঠিক করা, `shops` রেকর্ড Proxied (কমলা) করা।
2. Worker-এ `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ZONE_ID` আর `CUSTOM_DOMAIN_MODE` = `cloudflare`।
3. পরের দিনের cron (বা সেলারের "যাচাই করুন") সব ডোমেইন Cloudflare-এ যোগ করে নেয়। সব চালু দেখালে Lightsail বন্ধ করা যায়।

খালি ডোমেইনে (A রেকর্ড) যারা লাগিয়েছেন, Cloudflare for SaaS-এ তাদের www-এ সরতে হবে — বদলানোর আগে HQ থেকে দেখে নিন।

## সমস্যা হলে

| যা দেখছেন | কারণ / করণীয় |
| --- | --- |
| `check`-এ প্রথম লাইন `HTTP 404` | ডোমেইনটা কোনো দোকানে লাগানো নেই, বা প্যাকেজে নিজের ডোমেইন নেই, বা Worker-এ `DOMAIN_PROXY_SECRET` আর সার্ভারের চাবি আলাদা (`sudo sellpunch-edge key` মিলিয়ে দেখুন) |
| `HTTP 403` বা `503` | Cloudflare সার্ভারটাকে বট ভেবে আটকাচ্ছে — Security → Bots-এ **Bot Fight Mode** বন্ধ রাখুন |
| ড্যাশবোর্ডে "কারণ: আমাদের সার্ভারের দিকে সমস্যা" | Caddy পর্যন্ত এসেছে কিন্তু Worker চাবি মেলায়নি — উপরের মতোই চাবি মেলান |
| "কারণ: SSL এখনো তৈরি হয়নি" অনেকক্ষণ | `sudo sellpunch-edge logs` — ডোমেইনে CAA রেকর্ড Let's Encrypt আটকাচ্ছে কিনা, বা সপ্তাহের সীমা |
| "কারণ: ডোমেইনে পুরনো AAAA রেকর্ড আছে" | সেলারকে ডোমেইনের AAAA (IPv6) রেকর্ড মুছতে বলুন |

## ফাইল

| ফাইল | কাজ |
| --- | --- |
| `Caddyfile` | Caddy-র সেটিং — `setup.sh`-এর ভেতরেও হুবহু একই লেখা (টেস্ট মিলিয়ে দেখে), বদলালে দুই জায়গায় |
| `setup.sh` | নতুন সার্ভারে সব বসানো; আবার চালালে Caddyfile হালনাগাদ (চাবি একই থাকে) |
| `../../cloudflare/src/edge.ts` | Worker-এর দিক: চাবি মেলানো, ঠিকানা বদল, উত্তরে `X-SP-Edge: 1` |
| `../../store/domains.py` | `mode()`, `edge_allows` (Caddy-র প্রশ্ন), `_edge_check` (যাচাই), `refresh_all` (প্রতিদিন) |
