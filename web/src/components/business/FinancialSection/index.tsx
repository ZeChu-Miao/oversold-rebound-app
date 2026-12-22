import classNames from 'classnames';
import { useState } from 'react';
import type { CumulativeReport, QuarterRecord } from '../../../types/stock';
import { formatYoy } from '../../../utils/format';
import styles from './index.module.less';

export interface FinancialSectionProps {
  quarters?: QuarterRecord[];
  latestQuarter?: QuarterRecord | null;
  latestCumulative?: CumulativeReport | null;
  asOfDate: string;
}

export function FinancialSection({
  quarters = [],
  latestQuarter,
  latestCumulative,
  asOfDate,
}: FinancialSectionProps) {
  const [open, setOpen] = useState(false);

  if (quarters.length === 0) return null;

  const latest = latestQuarter || quarters[0];
  const latestSummary = `${latest.period} 单季 ${latest.netProfitText} (${formatYoy(latest.yoyPct)})`;

  return (
    <>
      <div className={styles.subRow} onClick={() => setOpen((v) => !v)}>
        <div className={styles.subLeft}>
          <span className={styles.finBars}>
            {quarters.map((q) => (
              <span
                key={q.reportDate || q.period}
                className={classNames(styles.finBarSeg, `dot-${q.status}`)}
                title={q.period}
              />
            ))}
          </span>
          <span className={classNames(styles.subText, 'num')}>{latestSummary}</span>
        </div>
        <span className={styles.subToggle}>{open ? '收起 ▴' : '财报 ▾'}</span>
      </div>

      <div className={classNames(styles.drawerAnim, open && styles.open)}>
        <div className={styles.drawerInner}>
          <div className={styles.finDrawer}>
            {latestCumulative && (
              <div className={styles.cumRow}>
                <span className={styles.cumLeft}>
                  <span className={classNames('dot', `dot-${latestCumulative.status}`)} />
                  <span>{latestCumulative.period}</span>
                  <span className={styles.cumTag}>
                    {latestCumulative.isAnnual ? '全年' : '累计'}
                  </span>
                </span>
                <span className={classNames(styles.cumRight, 'num')}>
                  <span className={styles.cumProfit}>{latestCumulative.netProfitText}</span>
                  <span
                    className={classNames(
                      latestCumulative.yoyPct !== null &&
                        latestCumulative.yoyPct !== undefined &&
                        (latestCumulative.yoyPct > 0 ? styles.yoyPos : styles.yoyNeg),
                    )}
                  >
                    {formatYoy(latestCumulative.yoyPct)}
                  </span>
                </span>
              </div>
            )}

            <table className={styles.finTable}>
              <thead>
                <tr>
                  <th>单季度</th>
                  <th className={styles.alignRight}>归母净利润</th>
                  <th className={styles.alignRight}>同比</th>
                </tr>
              </thead>
              <tbody>
                {quarters.map((q) => (
                  <tr key={q.reportDate || q.period}>
                    <td>
                      <span
                        className={classNames('dot', `dot-${q.status}`)}
                        style={{ marginRight: 6, verticalAlign: 'middle' }}
                      />
                      {q.period}
                    </td>
                    <td className={classNames(styles.alignRight, styles.profitCell, 'num')}>
                      {q.netProfitText}
                    </td>
                    <td
                      className={classNames(
                        styles.alignRight,
                        'num',
                        q.yoyPct !== null &&
                          q.yoyPct !== undefined &&
                          (q.yoyPct > 0 ? styles.yoyPos : styles.yoyNeg),
                      )}
                    >
                      {formatYoy(q.yoyPct)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div className={styles.footnote}>
              <span>绿盈增 · 黄盈降 · 红亏损（新→旧）</span>
              <span className="num">截至 {asOfDate}</span>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
