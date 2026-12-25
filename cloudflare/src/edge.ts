/**
 * সেলারদের নিজের ডোমেইনের দ্বিতীয় পথ: AWS Lightsail-এর Caddy (../../deploy/edge/)।
 *
 * Cloudflare for SaaS চালু না থাকলে সেলারের www.rahimfashion.com → shops.sellpunch.com (DNS only) → Lightsail-এর Caddy।
 * Caddy নিজে SSL বসায় (Let's Encrypt), তারপর রিকোয়েস্টটা https://sellpunch.com-এ এই Worker-এ পাঠায়, সাথে:
 *   X-SP-Host        কাস্টমার যে ঠিকানায় এসেছিল (www.rahimfashion.com)
 *   X-SP-Client-IP   কাস্টমারের আসল IP
 *   X-SP-Proxy-Key   গোপন চাবি — Worker-এর Secret DOMAIN_PROXY_SECRET-এর সাথে হুবহু মিললে তবেই বিশ্বাস
 * চাবি মিললে Worker ঠিকানাটা কাস্টমারের ডোমেইনে বদলে কন্টেইনারে পাঠায়, তাই Django ঠিক Cloudflare for SaaS-এর মতোই
 * দেখে (store/middleware.py — কিছু বদলাতে হয়নি)। চাবি না মিললে হেডারগুলো ফেলে দিয়ে সাধারণ sellpunch.com রিকোয়েস্ট।
 */

export const EDGE_HOST_HEADER = 'X-SP-Host';
export const EDGE_KEY_HEADER = 'X-SP-Proxy-Key';
export const EDGE_IP_HEADER = 'X-SP-Client-IP';
/** উত্তরে বসে — Django-র "যাচাই করুন" এটা দেখে বোঝে পুরো পথটা (Caddy → Cloudflare → Worker) কাজ করছে */
export const EDGE_MARK_HEADER = 'X-SP-Edge';

const HOST_RE = /^(?=.{3,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/;
const IP_RE = /^[0-9a-f.:]{2,45}$/i;

export interface EdgeRequest {
	host: string;
	clientIp: string | null;
}

async function sameSecret(given: string, expected: string): Promise<boolean> {
	// দুটোর hash মেলানো — লম্বা আলাদা হলেও সময় একই লাগে, তাই চাবি আন্দাজ করা যায় না
	const enc = new TextEncoder();
	const [a, b] = await Promise.all([
		crypto.subtle.digest('SHA-256', enc.encode(given)),
		crypto.subtle.digest('SHA-256', enc.encode(expected)),
	]);
	return crypto.subtle.timingSafeEqual(a, b);
}

/**
 * Caddy থেকে আসা রিকোয়েস্ট হলে কাস্টমারের ডোমেইন আর IP; নইলে null। হেডারগুলো সবসময় মুছে দেয়
 * (headers হলো কন্টেইনারে যাবে এমন কপি), যাতে কেউ বাইরে থেকে বানিয়ে পাঠালেও Django পর্যন্ত না যায়।
 */
export async function readEdge(headers: Headers, secret: unknown): Promise<EdgeRequest | null> {
	const host = (headers.get(EDGE_HOST_HEADER) || '').trim().toLowerCase().replace(/\.$/, '');
	const key = headers.get(EDGE_KEY_HEADER) || '';
	const ip = (headers.get(EDGE_IP_HEADER) || '').trim();
	headers.delete(EDGE_HOST_HEADER);
	headers.delete(EDGE_KEY_HEADER);
	headers.delete(EDGE_IP_HEADER);
	if (!host || !key || typeof secret !== 'string' || secret.length < 32) return null;
	if (!HOST_RE.test(host) || !(await sameSecret(key, secret))) return null;
	return { host, clientIp: IP_RE.test(ip) ? ip : null };
}
