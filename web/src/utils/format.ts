const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'] as const;

export function weekdayLabel(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  return WEEKDAYS[new Date(y, m - 1, d).getDay()] ?? '';
}

export function cleanNoticeTitle(title: string, stockName?: string): string {
  let clean = String(title || '').trim();
  if (stockName && (clean.startsWith(`${stockName}:`) || clean.startsWith(`${stockName}：`))) {
    clean = clean.slice(stockName.length + 1).trim();
  }
  return clean;
}

export function formatYoy(yoy: number | null | undefined): string {
  if (yoy === null || yoy === undefined) return '--';
  const num = Number(yoy);
  return `${num > 0 ? '+' : ''}${num.toFixed(1)}%`;
}

export function splitPct(pct: number): { intPart: string; decPart: string } {
  const fixed = Number(pct).toFixed(2);
  const dotIdx = fixed.indexOf('.');
  return {
    intPart: fixed.slice(0, dotIdx),
    decPart: `${fixed.slice(dotIdx)}%`,
  };
}

export function tonghuashunUrl(code: string): string {
  return `https://m.10jqka.com.cn/stockpage/hs_${code}/`;
}

export const EASTMONEY_ART_CODE_RE = /^AN[0-9A-Za-z_]{6,40}$/;

export async function copyTextToClipboard(text: string): Promise<void> {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  document.execCommand('copy');
  document.body.removeChild(ta);
}
