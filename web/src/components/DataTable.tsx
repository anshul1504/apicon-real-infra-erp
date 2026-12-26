import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { App, Button, Form, Modal, Popconfirm, Space, Table as AntTable } from 'antd';
import type { TableProps } from 'antd';
import { CloseOutlined, DownloadOutlined } from '@ant-design/icons';
import { exportRegister } from './RegisterOverview';
import { errorText } from '../lib/api';

const SNO = /^(#|s\.? ?no\.?|sr\.? ?no\.?|sl\.? ?no\.?|serial( no\.?)?)$/i;
const SIZES = [20, 50, 100, 200, 500, 1000];

/** A bulk action on the selected rows. The page adds only the actions the user's role allows
 *  (the server checks every row again). `form` opens a small dialog first; its values reach `run`. */
export type BulkAction<T = any> = {
  key: string; label: string; icon?: ReactNode; danger?: boolean;
  /** ask before running (no form) */
  confirm?: string;
  /** Form.Items asked once for all rows (e.g. new category, reason) */
  form?: ReactNode;
  /** rows this action applies to; others are skipped and counted */
  when?: (row: T) => boolean;
  run: (row: T, values: any) => Promise<unknown>;
};

/** Every table in BridgeLink: antd Table plus
 *  - S.No. as the first column (continues across pages: page 2 of 20 rows starts at 21),
 *  - page sizes up to 1000 rows and a "1–100 of 460" total,
 *  - checkbox selection on register tables: select page / select all rows / invert / clear,
 *    "Export selected" and the page's role-wise bulk actions (edit, deactivate, delete …),
 *  - an Export button on register-style tables (not size="small" detail tables, not when the page has its own export).
 *  Export takes the rows the table was given (after the page's own filters), tree rows flattened. */
function DataTable<T extends object>(p: TableProps<T> & { exportName?: string; noExport?: boolean; noSerial?: boolean; noSelect?: boolean; bulk?: BulkAction<T>[]; onBulkDone?: () => void }) {
  const { exportName, noExport, noSerial, noSelect, bulk, onBulkDone, ...rest } = p;
  const { message, notification } = App.useApp();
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

  // ---- selection -------------------------------------------------------------------------------------------------
  const rk = rest.rowKey;
  const keyOf = (r: any, i?: number): React.Key => typeof rk === 'function' ? (rk as any)(r, i) : r?.[(rk as string) ?? 'key'];
  const selectable = !noSelect && !rest.rowSelection && !!rk && rest.size !== 'small' && !tree;
  const [sel, setSel] = useState<React.Key[]>([]);
  const byKey = useMemo(() => new Map(rows.map((r, i) => [keyOf(r, i), r])), [source]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setSel(s => { const n = s.filter(k => byKey.has(k)); return n.length === s.length ? s : n; }); }, [byKey]);
  const picked = sel.map(k => byKey.get(k)).filter(Boolean) as T[];
  const [busy, setBusy] = useState<string>();
  const [asking, setAsking] = useState<BulkAction<T>>();
  const [form] = Form.useForm();

  const runBulk = async (a: BulkAction<T>, values: any) => {
    const todo = a.when ? picked.filter(a.when) : picked, skipped = picked.length - todo.length;
    if (!todo.length) { message.warning(`${a.label}: none of the selected rows qualify`); return; }
    setBusy(a.key);
    const fails: string[] = []; let ok = 0, n = 0;
    const key = `bulk-${a.key}`;
    const queue = [...todo];
    const worker = async () => {
      for (let r = queue.shift(); r; r = queue.shift()) {
        try { await a.run(r, values); ok++; } catch (e) { fails.push(errorText(e)); }
        n++; message.loading({ key, content: `${a.label}: ${n} / ${todo.length}`, duration: 0 });
      }
    };
    await Promise.all(Array.from({ length: Math.min(4, todo.length) }, worker));
    message.destroy(key); setBusy(undefined); setAsking(undefined);
    const uniq = [...new Set(fails)];
    const desc = [skipped ? `${skipped} skipped (not applicable)` : '', ...uniq.slice(0, 4).map(f => `• ${f}`), uniq.length > 4 ? `… ${uniq.length - 4} more reasons` : ''].filter(Boolean).join('\n');
    (fails.length ? notification.warning : notification.success)({
      message: `${a.label}: ${ok} done${fails.length ? `, ${fails.length} failed` : ''}`,
      description: desc ? <div style={{ whiteSpace: 'pre-line' }}>{desc}</div> : undefined, placement: 'bottomRight',
    });
    setSel([]); onBulkDone?.();
  };

  const rowSelection = selectable ? {
    selectedRowKeys: sel, columnWidth: 40, preserveSelectedRowKeys: false,
    onChange: (k: React.Key[]) => setSel(k),
    selections: [
      { key: 'all', text: `Select all ${rows.length} rows`, onSelect: () => setSel(rows.map((r, i) => keyOf(r, i))) },
      AntTable.SELECTION_INVERT, AntTable.SELECTION_NONE,
    ],
  } : rest.rowSelection;
  // ticking a checkbox must not open the row
  const onRow = rest.onRow && selectable ? (r: T, i?: number) => {
    const o: any = rest.onRow!(r, i) ?? {};
    return { ...o, onClick: (e: any) => { if ((e.target as HTMLElement).closest('.ant-table-selection-column')) return; o.onClick?.(e); } };
  } : rest.onRow;

  const cols = (rest.columns ?? []) as any[];
  const hasSno = cols.some(c => typeof c?.title === 'string' && SNO.test(c.title.trim()));
  const columns = noSerial || hasSno || tree || !cols.length ? cols : [
    { title: 'S.No.', key: '__sno', width: 64, align: 'center' as const, className: 'sno-col', fixed: cols[0]?.fixed ? 'left' : undefined,
      render: (_: any, __: any, i: number) => (pagination ? (cur - 1) * size : 0) + i + 1 },
    ...cols,
  ];
  const table = <AntTable<T> {...rest} onRow={onRow as any} rowSelection={rowSelection as any} columns={columns} pagination={pagination as any} />;
  const name = exportName || (document.querySelector('.page-header h1, h1')?.textContent ?? 'Register').trim();
  const showExport = !dup && !noExport && rest.size !== 'small' && rows.length > 0;
  if (!showExport && !picked.length) return table;

  const bar = picked.length ? <div className="data-table-sel">
    <b>{picked.length} selected</b>
    {picked.length < rows.length && <Button size="small" type="link" onClick={() => setSel(rows.map((r, i) => keyOf(r, i)))}>Select all {rows.length}</Button>}
    <Space wrap size={6}>
      <Button size="small" icon={<DownloadOutlined />} onClick={() => exportRegister(name, picked as any[])}>Export selected</Button>
      {(bulk ?? []).filter(a => !a.when || rows.some(a.when)).map(a => {
        const n = a.when ? picked.filter(a.when).length : picked.length;
        const btn = (click?: () => void) => <Button key={a.key} size="small" danger={a.danger} icon={a.icon} loading={busy === a.key} disabled={!!busy || !n} onClick={click}>
          {a.label}{n !== picked.length ? ` (${n})` : ''}</Button>;
        if (a.form) return btn(() => { form.resetFields(); setAsking(a); });
        if (a.confirm) return <Popconfirm key={a.key} title={a.confirm} description={`${n} row${n === 1 ? '' : 's'}`} okText={a.label} okButtonProps={{ danger: a.danger }} onConfirm={() => runBulk(a, {})}>{btn()}</Popconfirm>;
        return btn(() => runBulk(a, {}));
      })}
    </Space>
    <Button size="small" type="text" icon={<CloseOutlined />} onClick={() => setSel([])} aria-label="Clear selection">Clear</Button>
  </div> : <div className="data-table-tools"><Button size="small" icon={<DownloadOutlined />} onClick={() => exportRegister(name, rows)}>Export</Button></div>;

  return <div className="data-table">
    {bar}
    {table}
    <Modal open={!!asking} title={asking ? `${asking.label} — ${(asking.when ? picked.filter(asking.when) : picked).length} rows` : ''} okText={asking?.label}
      okButtonProps={{ danger: asking?.danger }} confirmLoading={!!busy} onCancel={() => setAsking(undefined)} onOk={() => form.submit()} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={(v) => asking && runBulk(asking, v)}>{asking?.form}</Form>
    </Modal>
  </div>;
}

export const Table = Object.assign(DataTable, {
  SELECTION_ALL: AntTable.SELECTION_ALL, SELECTION_INVERT: AntTable.SELECTION_INVERT, SELECTION_NONE: AntTable.SELECTION_NONE,
  SELECTION_COLUMN: AntTable.SELECTION_COLUMN, EXPAND_COLUMN: AntTable.EXPAND_COLUMN, Summary: AntTable.Summary, Column: AntTable.Column, ColumnGroup: AntTable.ColumnGroup,
});
export default Table;
