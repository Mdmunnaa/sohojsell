/**
 * কয়টা কন্টেইনারে ট্রাফিক ভাগ হবে (wrangler.jsonc → vars.APP_INSTANCES)। wrangler.jsonc-এর max_instances অন্তত
 * এর দ্বিগুণ রাখতে হয় — Secret বদলালে বা deploy-এ কিছুক্ষণ পুরনো আর নতুন দুই সেট একসাথে থাকে।
 */
export const MAX_APP_INSTANCES = 5;
export function instanceCount(value: unknown): number {
	const n = Number.parseInt(String(value ?? '1'), 10);
	return Number.isFinite(n) ? Math.min(Math.max(n, 1), MAX_APP_INSTANCES) : 1;
}

/** প্রথমটার নাম আগের মতোই (main-<ছাপ>), তাই সংখ্যা বাড়ালে চালু কন্টেইনার বদলায় না */
export function instanceName(stamp: string, index: number): string {
	return index === 0 ? `main-${stamp}` : `main-${stamp}-${index}`;
}
