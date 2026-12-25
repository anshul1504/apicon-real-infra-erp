import { useEffect, useRef, useState } from 'react';
import { Button, Table as AntTable } from 'antd';
import type { TableProps } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { exportRegister } from './RegisterOverview';

/** antd Table with an Export button for register-style tables (not size="small" detail tables).
 *  Exports the rows it was given (after the page's own filters), Excel-ready CSV. */
function DataTable<T extends object>(p: TableProps<T> & { exportName?: string; noExport?: boolean }) {
  const { exportName, noExport, ...rest } = p;
  // tree tables (WBS, schedule): export every level, not just the top rows
  const flat = (xs: any[]): any[] => xs.flatMap(x => Array.isArray(x?.children) && x.children.length ? [{ ...x, children: undefined }, ...flat(x.children)] : [x]);
  const rows = flat((rest.dataSource ?? []) as any[]);
  const ref = useRef<HTMLDivElement>(null);
  const [dup, setDup] = useState(false);
  // the page already has its own Export (server CSV etc.) → don't show a second one
  useEffect(() => { setDup([...document.querySelectorAll('main button, .ant-layout-content button')].some(b => !b.closest('.data-table') && /^(export|export csv|download csv)$/i.test((b.textContent ?? '').trim()))); });
  const show = !dup && !noExport && rest.size !== 'small' && rows.length > 0;
  const table = <AntTable<T> {...rest} />;
  if (!show) return table;
  const name = exportName || (document.querySelector('.page-header h1, h1')?.textContent ?? 'Register').trim();
  return <div className="data-table" ref={ref}>
    <div className="data-table-tools"><Button size="small" icon={<DownloadOutlined />} onClick={() => exportRegister(name, rows)}>Export</Button></div>
    {table}
  </div>;
}

export const Table = Object.assign(DataTable, {
  SELECTION_ALL: AntTable.SELECTION_ALL, SELECTION_INVERT: AntTable.SELECTION_INVERT, SELECTION_NONE: AntTable.SELECTION_NONE,
  SELECTION_COLUMN: AntTable.SELECTION_COLUMN, EXPAND_COLUMN: AntTable.EXPAND_COLUMN, Summary: AntTable.Summary, Column: AntTable.Column, ColumnGroup: AntTable.ColumnGroup,
});
export default Table;
