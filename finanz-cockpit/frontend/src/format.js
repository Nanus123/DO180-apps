const whole = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 0 });
const two = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const chf = (v) => (v === null || v === undefined ? "–" : `CHF ${whole.format(v)}`);
export const num = (v) => (v === null || v === undefined ? "–" : two.format(v));
export const pct = (v, digits = 1) => (v === null || v === undefined ? "–" : `${(v * 100).toFixed(digits)}%`);
export const signed = (v) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)}%`);
const short = (v, digits) => Number(v.toFixed(digits));
// Enough decimals that neighbouring axis ticks never get the same label.
export const compact = (v) =>
  Math.abs(v) >= 1e6 ? `${short(v / 1e6, 2)}M` : Math.abs(v) >= 1e3 ? `${short(v / 1e3, Math.abs(v) < 1e4 ? 2 : 1)}k` : `${Math.round(v)}`;
export const day = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "–");
