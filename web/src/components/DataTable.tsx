import { useEffect, useState } from 'react';
import { Button, Table as AntTable } from 'antd';
import type { TableProps } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { exportRegister } from './RegisterOverview';

const SNO = /^(#|s\.? ?no\.?|sr\.? ?no\.?|sl\.? ?no\.?|serial( no\.?)?)$/i;
const SIZES = [20, 50, 100, 200, 500, 1000];

/** Every table in BridgeLink: antd Table plus
 *  - S.No. as the first column (continues across pages: page 2 of 20 rows starts at 21),
 *  - page sizes up to 1000 rows and a "1–100 of 460" total,
 *  - an Export button on register-style tables (not size="small" detail tables, not when the page has its own export).
 *  Export takes the rows the table was given (after the page's own filters), tree rows flattened. */
function DataTable<T extends object>(p: TableProps<T> & { exportName?: string; noExport?: boolean; noSerial?: boolean }) {
  const { exportName, noExport, noSerial, ...rest } = p;
  const flat = (xs: any[]): any[] => xs.flatMap(x => Array.isArray(x?.children) && x.children.length ? [{ ...x, children: undefined }, ...flat(x.children)] : [x]);
  const source = (rest.dataSource ?? []) as any[];
  const rows = flat(source);
  const tree = rows.length !== source.length;
  const [dup, setDup] = useState(false);
  // the page already has its own Export (server CSV etc.) → don't show a second one
  useEffect(() => { setDup([...document.querySelectorAll('main button, .ant-layout-content button')].some(b => !b.closest('.data-table') && /^(export|export csv|download csv)$/i.test((b.textContent ?? '').trim()))); });

  // pagination: keep the page's own settings, add bigger sizes + total; controlled here so S.No. knows the page
  const pg0 = rest.pagination;
  const own = typeof pg0 === 'object' ? pg0 : {};
  const [page, setPage] = useState({ current: 1, size: own.defaultPageSize || own.pageSize || 10 });
  useEffect(() => { setPage(x => ({ ...x, current: 1 })); }, [source.length]);
  const cur = own.current ?? page.current, size = own.pageSize ?? page.size;
  const pagination = pg0 === false ? false : {
    ...own, current: cur, pageSize: size, showSizeChanger: true, pageSizeOptions: SIZES,
    showTotal: (t: number, [a, b]: [number, number]) => `${a}–${b} of ${t}`,
    onChange: (c: number, s: number) => { setPage({ current: s !== size ? 1 : c, size: s }); own.onChange?.(c, s); },
  };

  const cols = (rest.columns ?? []) as any[];
  const hasSno = cols.some(c => typeof c?.title === 'string' && SNO.test(c.title.trim()));
  const columns = noSerial || hasSno || tree || !cols.length ? cols : [
    { title: 'S.No.', key: '__sno', width: 64, align: 'center' as const, className: 'sno-col', fixed: cols[0]?.fixed ? 'left' : undefined,
      render: (_: any, __: any, i: number) => (pagination ? (cur - 1) * size : 0) + i + 1 },
    ...cols,
  ];
  const table = <AntTable<T> {...rest} columns={columns} pagination={pagination as any} />;
  const show = !dup && !noExport && rest.size !== 'small' && rows.length > 0;
  if (!show) return table;
  const name = exportName || (document.querySelector('.page-header h1, h1')?.textContent ?? 'Register').trim();
  return <div className="data-table">
    <div className="data-table-tools"><Button size="small" icon={<DownloadOutlined />} onClick={() => exportRegister(name, rows)}>Export</Button></div>
    {table}
  </div>;
}

export const Table = Object.assign(DataTable, {
  SELECTION_ALL: AntTable.SELECTION_ALL, SELECTION_INVERT: AntTable.SELECTION_INVERT, SELECTION_NONE: AntTable.SELECTION_NONE,
  SELECTION_COLUMN: AntTable.SELECTION_COLUMN, EXPAND_COLUMN: AntTable.EXPAND_COLUMN, Summary: AntTable.Summary, Column: AntTable.Column, ColumnGroup: AntTable.ColumnGroup,
});
export default Table;
