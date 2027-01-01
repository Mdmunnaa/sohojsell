/**
 * SellPunch — Cloudflare Worker
 *
 * সব রিকোয়েস্ট Django কন্টেইনারে (SellPunchApp) পাঠায় — wrangler.jsonc-এর APP_INSTANCES যতগুলো, তাদের মধ্যে ভাগ করে।
 *   অ্যাপ কোনো তথ্য নিজের কাছে রাখে না (ডাটাবেস, R2, আর দরকারি ক্যাশ ডাটাবেসে), তাই যেকোনো কন্টেইনারে গেলেই চলে।
 *   ভিড় বাড়লে শুধু সংখ্যাটা বাড়িয়ে push; cron-এর কাজ সবসময় প্রথম কন্টেইনারে, বাকিগুলো শুধু জাগিয়ে রাখা।
 * - ড্যাশবোর্ডের Variables & Secrets-এ যা দেবেন (SECRET_KEY, DATABASE_URL, R2_... ইত্যাদি),
 *   সব কন্টেইনারে environment variable হিসেবে যায়।
 * - /static/ ফাইল Cloudflare-এর cache-এ রাখে, তাই সেগুলোর জন্য কন্টেইনার খাটে না।
 * - KEEP_WARM = "true" হলে প্রতি ৫ মিনিটে একবার সাড়া নেয়, তাই সার্ভার ঘুমায় না।
 * - দিনে একবার (সকাল ১০টা, বাংলাদেশ) /internal/cron/daily/ — বাকির অটো-তাগাদা। Secrets-এ CRON_SECRET লাগে।
 * - প্রতি ৫ মিনিটে (KEEP_WARM চালু আর CRON_SECRET থাকলে) /internal/cron/live/ — লাইভে বিক্রির আটকানো পিসের সময় শেষ,
 *   টাকা না আসা অর্ডার বাতিল, লাইনের পালা (store/live.py)। এটাই সার্ভার জাগিয়ে রাখে; CRON_SECRET না থাকলে /healthz/।
 * - *.sellpunch.com-এর সব ঠিকানা এই Worker-এ আসে; ছবির ডোমেইন (R2_PUBLIC_DOMAIN) আর PASS_THROUGH_HOSTS-এর
 *   ঠিকানাগুলো Django-তে না পাঠিয়ে সরাসরি নিজের জায়গায় যায়।
 * - মূল ঠিকানা একটাই (PRIMARY_HOST): www.sellpunch.com আর cf.sellpunch.com সেখানে পাঠিয়ে দেয় (Google-এ দুই কপি না)।
 * - কন্টেইনারের সাথে সংযোগ হঠাৎ কেটে গেলে পাতা খোলার অনুরোধ নিজে আবার পাঠায়, বাকিগুলোয় বাংলায় বুঝিয়ে বলে (src/retry.ts)।
 * - সেলারের নিজের ডোমেইন Lightsail-এর Caddy হয়ে এলে (Secret DOMAIN_PROXY_SECRET মিললে) ঠিকানা বদলে সেই ডোমেইনের
 *   রিকোয়েস্ট হিসেবে কন্টেইনারে পাঠায় (src/edge.ts, ../deploy/edge/)।
 */
import { Container, getContainer, type StopParams } from '@cloudflare/containers';
import { EDGE_MARK_HEADER, readEdge } from './edge';
import { instanceCount, instanceName } from './instances';
import { sendWithRetry } from './retry';

// Env টাইপ wrangler.jsonc থেকে বানানো (npm run types → worker-configuration.d.ts)

/** শুধু Worker-এর নিজের মান — কন্টেইনারে যায় না, আর বদলালেও চালু কন্টেইনার বদলায় না (stampOf) */
const WORKER_ONLY = new Set(['APP_INSTANCES']);

/** Worker-এর লেখা (string) মানগুলো কন্টেইনারের env; বাইন্ডিং (APP ইত্যাদি) বাদ। */
function appEnv(env: Env): Record<string, string> {
	const vars: Record<string, string> = { DEBUG: '0' };
	for (const [name, value] of Object.entries(env as unknown as Record<string, unknown>)) {
		if (typeof value === 'string' && !WORKER_ONLY.has(name)) vars[name] = value;
	}
	vars.PORT = '8080';
	return vars;
}

export class SellPunchApp extends Container<Env> {
	defaultPort = 8080;
	// কোনো রিকোয়েস্ট না এলে ১৫ মিনিট পর ঘুমায় (KEEP_WARM চালু থাকলে ঘুমায় না)
	sleepAfter = '15m';
	// চালু হয়েছে কিনা এই ঠিকানায় দেখে (Django-র /healthz/, ডাটাবেস ছোঁয় না)
	pingEndpoint = 'localhost/healthz/';
	envVars = appEnv(this.env);

	// কন্টেইনার কখন চালু/বন্ধ হলো, কেন — Observability-র লগে। exitCode 137 = মেমরি ফুরিয়ে বা জোর করে বন্ধ,
	// 0/143 = deploy বা Cloudflare-এর স্বাভাবিক বদল। "Container suddenly disconnected" কেন হলো সেটা এখান থেকে বোঝা যায়।
	override onStart(): void {
		console.log(JSON.stringify({ event: 'container_started' }));
	}

	override onStop(params: StopParams): void {
		console.log(JSON.stringify({ event: 'container_stopped', exitCode: params.exitCode, reason: params.reason }));
	}
}

/** সরাসরি Cloudflare-এ ঢোকার ঠিকানা — মূল ঠিকানা অন্য হলে সেখানে পাঠিয়ে দেয় */
const DIRECT_HOST = 'cf.sellpunch.com';

function hostOf(value: string): string {
	return value.trim().toLowerCase().replace(/^https?:\/\//, '').replace(/[/:].*$/, '');
}

/** যেসব ঠিকানা Django-র না (যেমন R2-এর ছবির ডোমেইন media.sellpunch.com) — Secrets থেকে */
function passThroughHosts(vars: Record<string, unknown>): Set<string> {
	const hosts = new Set<string>();
	for (const value of [vars.R2_PUBLIC_DOMAIN, vars.PASS_THROUGH_HOSTS]) {
		if (typeof value !== 'string') continue;
		for (const part of value.split(',')) {
			const host = hostOf(part);
			if (host) hosts.add(host);
		}
	}
	return hosts;
}

// wrangler.jsonc-এর triggers.crons-এর সাথে হুবহু মিলতে হবে
const DAILY_CRON = '0 4 * * *'; // ০৪:০০ UTC = সকাল ১০টা বাংলাদেশ

/**
 * Secrets-এর একটা ছোট ছাপ (hash)। চালু কন্টেইনার পুরনো Secrets নিয়েই চলতে থাকে, তাই ড্যাশবোর্ডে কোনো Secret
 * বদলালে নামটাও বদলে যায় → নতুন Secrets নিয়ে নতুন কন্টেইনার চালু হয়; পুরনোটা ট্রাফিক না পেয়ে ১৫ মিনিটে ঘুমায়।
 */
let envStamp: string | undefined;
async function stampOf(env: Env): Promise<string> {
	if (envStamp) return envStamp;
	const vars = appEnv(env);
	const text = JSON.stringify(Object.keys(vars).sort().map((name) => [name, vars[name]]));
	const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
	envStamp = [...new Uint8Array(digest)].slice(0, 6).map((b) => b.toString(16).padStart(2, '0')).join('');
	return envStamp;
}

/** রিকোয়েস্ট যেকোনো একটা কন্টেইনারে (এলোমেলো ভাগ)। আবার চেষ্টা করলে (retry) অন্যটায়ও যেতে পারে। */
async function app(env: Env) {
	const count = instanceCount((env as unknown as Record<string, unknown>).APP_INSTANCES);
	return appAt(env, count > 1 ? Math.floor(Math.random() * count) : 0);
}

/** নির্দিষ্ট কন্টেইনার — cron-এর কাজ একবারই হওয়ার কথা, তাই সেগুলো সবসময় ০ নম্বরে */
async function appAt(env: Env, index: number) {
	return getContainer(env.APP, instanceName(await stampOf(env), index));
}

/**
 * রিকোয়েস্ট কন্টেইনারে। edgeHost থাকলে (Lightsail-এর Caddy থেকে) ঠিকানাটা কাস্টমারের ডোমেইনের —
 * https://www.rahimfashion.com/... — তাই Django সেই দোকানটাই খোলে; উত্তরে X-SP-Edge: 1 বসে।
 */
async function toContainer(
	request: Request,
	env: Env,
	ctx: ExecutionContext,
	headers: Headers,
	url: URL,
	edgeHost: string | null,
	clientIp: string | null,
): Promise<Response> {
	const target = new URL(url);
	if (edgeHost) {
		target.protocol = 'https:';
		target.hostname = edgeHost;
		target.port = '';
		headers.set('Host', edgeHost);
	}
	// Django যেন বোঝে রিকোয়েস্ট https আর কাস্টমারের আসল IP কোনটা
	headers.set('X-Forwarded-Proto', target.protocol.replace(':', ''));
	headers.set('X-Forwarded-Host', target.host);
	const ip = clientIp || request.headers.get('CF-Connecting-IP');
	if (ip) headers.set('X-Forwarded-For', ip);
	const base = new Request(request, { headers });
	const forwarded = edgeHost ? new Request(target.toString(), base) : base;

	// /static/ (CSS, JS, লোগো): নামেই সংস্করণ থাকে, তাই Cloudflare-এর cache থেকে দেওয়া নিরাপদ
	const cacheable = request.method === 'GET' && url.pathname.startsWith('/static/');
	if (cacheable) {
		const cached = await caches.default.match(request);
		if (cached) return cached;
	}

	// প্রতিবার নতুন stub — Durable Object নিজে নতুন করে চালু হলে (deploy) পুরনো stub আর কাজ করে না
	const response = await sendWithRetry(async (req) => (await app(env)).fetch(req), forwarded);

	if (cacheable && response.status === 200) {
		ctx.waitUntil(caches.default.put(request, response.clone()));
	}
	if (!edgeHost) return response;
	const marked = new Response(response.body, response);
	marked.headers.set(EDGE_MARK_HEADER, '1');
	return marked;
}

export default {
	async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
		const url = new URL(request.url);
		const vars = env as unknown as Record<string, unknown>;
		const host = url.hostname.toLowerCase();

		// ছবির ডোমেইন ইত্যাদি: Worker থেকে একই zone-এর ঠিকানায় fetch সরাসরি আসল জায়গায় যায় (এই Worker-এ ফেরে না)
		if (passThroughHosts(vars).has(host)) return fetch(request);

		// কন্টেইনারে যাবে এই হেডারগুলো। Lightsail-এর Caddy থেকে এলে (চাবি মিললে) edge = কাস্টমারের ডোমেইন আর IP;
		// চাবির হেডারগুলো যেকোনো অবস্থায় এখানেই মুছে যায় (src/edge.ts)
		const headers = new Headers(request.headers);
		const edge = await readEdge(headers, vars.DOMAIN_PROXY_SECRET);
		if (edge) return toContainer(request, env, ctx, headers, url, edge.host, edge.clientIp);

		// http:// → https:// (একই ঠিকানা)। নইলে Google http আর https দুটোকে আলাদা পাতা ধরে "Duplicate" দেখায়
		const primary = typeof vars.PRIMARY_HOST === 'string' ? hostOf(vars.PRIMARY_HOST) : '';
		if (url.protocol === 'http:' && host !== 'localhost' && host !== '127.0.0.1') {
			const toHost = primary && host === `www.${primary}` ? primary : url.host;
			const target = `https://${toHost}${url.pathname}${url.search}`;
			return Response.redirect(target, request.method === 'GET' || request.method === 'HEAD' ? 301 : 308);
		}

		// www.sellpunch.com আর (পুরোপুরি সরানোর পর) cf.sellpunch.com → sellpunch.com
		if (primary && host !== primary && (host === `www.${primary}` || host === DIRECT_HOST)) {
			const target = `https://${primary}${url.pathname}${url.search}`;
			return Response.redirect(target, request.method === 'GET' || request.method === 'HEAD' ? 301 : 308);
		}

		return toContainer(request, env, ctx, headers, url, null, request.headers.get('CF-Connecting-IP'));
	},

	async scheduled(controller: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
		const vars = env as unknown as Record<string, string | undefined>;
		const host = vars.PRIMARY_HOST || 'localhost';

		if (controller.cron === DAILY_CRON) {
			const secret = vars.CRON_SECRET;
			if (!secret) {
				console.log('daily cron: Secrets-এ CRON_SECRET নেই, তাই বাদ');
				return;
			}
			ctx.waitUntil(
				(await appAt(env, 0))
					.fetch(
						new Request(`https://${host}/internal/cron/daily/`, {
							method: 'POST',
							headers: { 'X-Forwarded-Proto': 'https', 'X-Cron-Secret': secret },
						}),
					)
					.then(async (res) => console.log('daily cron', res.status, await res.text())),
			);
			return;
		}

		if ((vars.KEEP_WARM ?? 'true') !== 'true') return;
		const secret = vars.CRON_SECRET;
		const warm = secret
			? new Request(`https://${host}/internal/cron/live/`, {
					method: 'POST',
					headers: { 'X-Forwarded-Proto': 'https', 'X-Cron-Secret': secret },
				})
			: new Request(`https://${host}/healthz/`, { headers: { 'X-Forwarded-Proto': 'https' } });
		ctx.waitUntil(
			(await appAt(env, 0)).fetch(warm).then(async (res) => {
				if (secret && res.status !== 200) console.log('live cron', res.status, await res.text());
				else await res.body?.cancel();
			}),
		);
		// বাকি কন্টেইনারগুলো শুধু জাগিয়ে রাখা (ঘুমালে পরের কাস্টমারকে চালু হওয়া পর্যন্ত অপেক্ষা করতে হতো)
		const count = instanceCount(vars.APP_INSTANCES);
		for (let index = 1; index < count; index++) {
			const ping = new Request(`https://${host}/healthz/`, { headers: { 'X-Forwarded-Proto': 'https' } });
			ctx.waitUntil(
				(await appAt(env, index))
					.fetch(ping)
					.then(async (res) => {
						if (res.status !== 200) console.log('warm', index, res.status);
						await res.body?.cancel();
					})
					.catch((error) => console.log('warm', index, String(error))),
			);
		}
	},
} satisfies ExportedHandler<Env>;
