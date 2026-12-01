import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import { downloadCsv, formatQuantity, Report, ReportRow } from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { openBlob, ReportKind, ReportService } from '../../core/services/operations.service';

type Kind = ReportKind;
type Format = 'money' | 'qty' | 'int' | 'pct';

interface Column {
  key: string;
  label: string;
  format: Format;
}

interface GroupConfig {
  key: string;
  title: string;
  hint?: string;
  first: string;
  columns: Column[];
  bar?: string;
}

interface Summary {
  key: string;
  label: string;
  format: Format;
  tone?: 'good' | 'bad' | 'warn';
}

const money = (key: string, label: string): Column => ({ key, label, format: 'money' });
const int = (key: string, label: string): Column => ({ key, label, format: 'int' });
const qty = (key: string, label: string): Column => ({ key, label, format: 'qty' });
const PROFIT_COLUMNS = [
  int('operations', 'Operaciones'),
  money('revenue', 'Venta'),
  money('purchase_cost', 'Costo'),
  money('expenses', 'Gastos'),
  money('profit', 'Utilidad'),
  { key: 'margin', label: 'Margen', format: 'pct' } as Column,
  money('realized_profit', 'Utilidad realizada'),
];

const REPORTS: Record<Kind, { title: string; description: string; summary: Summary[]; groups: GroupConfig[] }> = {
  sales: {
    title: 'Ventas',
    description: 'Cotizaciones emitidas en el periodo: lo vendido (aceptadas, sin IVA), la tasa de cierre y el ticket promedio.',
    summary: [
      { key: 'sales', label: 'Vendido sin IVA', format: 'money', tone: 'good' },
      { key: 'won', label: 'Cotizaciones ganadas', format: 'int' },
      { key: 'win_rate', label: 'Tasa de cierre', format: 'pct' },
      { key: 'average_ticket', label: 'Ticket promedio', format: 'money' },
    ],
    groups: [
      { key: 'by_month', title: 'Por mes', first: 'Mes', bar: 'sales', columns: [int('quotes', 'Cotizaciones'), int('won', 'Ganadas'), { key: 'win_rate', label: 'Cierre', format: 'pct' }, money('sales', 'Vendido'), money('average_ticket', 'Ticket promedio')] },
      { key: 'by_seller', title: 'Por vendedor', first: 'Vendedor', bar: 'sales', columns: [int('quotes', 'Cotizaciones'), int('won', 'Ganadas'), { key: 'win_rate', label: 'Cierre', format: 'pct' }, money('sales', 'Vendido'), money('average_ticket', 'Ticket promedio')] },
      { key: 'by_client', title: 'Clientes que más compran', first: 'Cliente', bar: 'sales', columns: [int('won', 'Compras'), money('sales', 'Vendido')] },
      { key: 'by_status', title: 'Cotizaciones por estado', first: 'Estado', bar: 'quotes', columns: [int('quotes', 'Cotizaciones'), money('amount', 'Importe sin IVA')] },
    ],
  },
  purchases: {
    title: 'Compras',
    description: 'Órdenes de compra emitidas en el periodo (sin borradores ni canceladas), lo pagado y lo pendiente.',
    summary: [
      { key: 'total', label: 'Comprado', format: 'money' },
      { key: 'paid', label: 'Pagado', format: 'money', tone: 'good' },
      { key: 'balance', label: 'Por pagar', format: 'money', tone: 'warn' },
      { key: 'overdue', label: 'Vencido', format: 'money', tone: 'bad' },
    ],
    groups: [
      { key: 'by_supplier', title: 'Por proveedor', first: 'Proveedor', bar: 'total', columns: [int('orders', 'Órdenes'), money('total', 'Total'), money('paid', 'Pagado'), money('balance', 'Saldo'), money('overdue', 'Vencido')] },
      { key: 'by_month', title: 'Por mes', first: 'Mes', bar: 'total', columns: [int('orders', 'Órdenes'), money('subtotal', 'Subtotal'), money('total', 'Total'), money('paid', 'Pagado'), money('balance', 'Saldo')] },
    ],
  },
  inventory: {
    title: 'Inventario',
    description: 'Valor actual del inventario y los movimientos registrados en el periodo.',
    summary: [
      { key: 'value', label: 'Valor del inventario', format: 'money' },
      { key: 'units', label: 'Unidades en existencia', format: 'qty' },
      { key: 'products', label: 'Productos', format: 'int' },
    ],
    groups: [
      { key: 'by_category', title: 'Valor por categoría (hoy)', first: 'Categoría', bar: 'value', columns: [int('products', 'Productos'), qty('units', 'Unidades'), money('value', 'Valor')] },
      { key: 'low_stock', title: 'Por reabastecer (hoy)', hint: 'Productos activos en su mínimo, por debajo o agotados.', first: 'Producto', columns: [qty('stock', 'Existencia'), qty('min_stock', 'Mínimo')] },
      { key: 'by_source', title: 'Movimientos del periodo por origen', first: 'Origen', bar: 'movements', columns: [int('movements', 'Movimientos'), qty('entries', 'Entradas'), qty('exits', 'Salidas')] },
      { key: 'top_products', title: 'Productos con más movimiento', first: 'Producto', bar: 'movements', columns: [int('movements', 'Movimientos'), qty('entries', 'Entradas'), qty('exits', 'Salidas')] },
    ],
  },
  profit: {
    title: 'Utilidad',
    description: 'Venta, costo, gastos y utilidad de las cotizaciones aceptadas emitidas en el periodo (sin IVA).',
    summary: [
      { key: 'revenue', label: 'Venta', format: 'money' },
      { key: 'purchase_cost', label: 'Costo de compra', format: 'money' },
      { key: 'expenses', label: 'Gastos', format: 'money' },
      { key: 'profit', label: 'Utilidad vendida', format: 'money', tone: 'good' },
      { key: 'margin', label: 'Margen', format: 'pct' },
      { key: 'realized_profit', label: 'Utilidad realizada (cobrado)', format: 'money' },
      { key: 'pending_review', label: 'Operaciones sin costo por revisar', format: 'int', tone: 'warn' },
    ],
    groups: [
      { key: 'by_month', title: 'Por mes', first: 'Mes', bar: 'profit', columns: PROFIT_COLUMNS },
      { key: 'by_seller', title: 'Por vendedor', first: 'Vendedor', bar: 'profit', columns: PROFIT_COLUMNS },
      { key: 'by_client', title: 'Clientes que más dejan', first: 'Cliente', bar: 'profit', columns: PROFIT_COLUMNS },
    ],
  },
  commissions: {
    title: 'Comisiones',
    description: 'Comisiones de las operaciones del periodo. Solo se liquidan cuando la venta está cobrada por completo.',
    summary: [
      { key: 'commission', label: 'Comisiones generadas', format: 'money' },
      { key: 'paid', label: 'Liquidadas', format: 'money', tone: 'good' },
      { key: 'pending', label: 'Listas para liquidar', format: 'money', tone: 'warn' },
      { key: 'awaiting', label: 'Esperando cobro', format: 'money' },
      { key: 'operations', label: 'Operaciones', format: 'int' },
    ],
    groups: [
      { key: 'by_seller', title: 'Por vendedor', first: 'Vendedor', bar: 'commission', columns: [int('operations', 'Operaciones'), money('revenue', 'Venta'), money('profit', 'Utilidad'), money('commission', 'Comisión'), money('paid', 'Liquidada'), money('pending', 'Lista para liquidar'), money('awaiting', 'Esperando cobro')] },
    ],
  },
  collections: {
    title: 'Cobranza',
    description: 'Cobros recibidos en el periodo y lo que cada cliente debe hoy (con IVA).',
    summary: [
      { key: 'collected', label: 'Cobrado en el periodo', format: 'money', tone: 'good' },
      { key: 'payments', label: 'Cobros', format: 'int' },
      { key: 'receivable', label: 'Por cobrar hoy', format: 'money', tone: 'warn' },
    ],
    groups: [
      { key: 'by_month', title: 'Cobrado por mes', first: 'Mes', bar: 'collected', columns: [int('payments', 'Cobros'), money('collected', 'Cobrado')] },
      { key: 'by_client', title: 'Saldo por cliente', first: 'Cliente', bar: 'receivable', columns: [int('sales_count', 'Ventas'), money('total_with_tax', 'Vendido con IVA'), money('collected', 'Cobrado'), money('receivable', 'Por cobrar'), money('overdue', 'Vencido')] },
    ],
  },
};

const MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

/** Reportes de compras, inventario, utilidad y comisiones con exportación CSV. */
@Component({
  selector: 'app-reports-page',
  imports: [RouterLink],
  templateUrl: './reports-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './reports-page.scss'],
})
export class ReportsPage {
  private readonly service = inject(ReportService);

  readonly kinds = (['sales', 'collections', 'purchases', 'inventory', 'profit', 'commissions'] as Kind[]).map((key) => ({ key, title: REPORTS[key].title }));
  readonly kind = signal<Kind>('sales');
  readonly pdfBusy = signal(false);
  readonly from = signal(`${localToday().slice(0, 4)}-01-01`);
  readonly to = signal(localToday());
  readonly report = signal<Report | null>(null);
  readonly loading = signal(true);
  readonly error = signal('');

  readonly config = computed(() => REPORTS[this.kind()]);

  constructor() {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.error.set('');
    this.service.get(this.kind(), this.from(), this.to()).subscribe({
      next: (report) => {
        this.report.set(report);
        this.loading.set(false);
      },
      error: (e) => {
        this.loading.set(false);
        this.report.set(null);
        this.error.set(e?.error?.detail?.message ?? 'No fue posible generar el reporte.');
      },
    });
  }

  select(kind: Kind): void {
    this.kind.set(kind);
    this.load();
  }

  preset(name: 'month' | 'year' | '12m' | 'last-month'): void {
    const today = localToday();
    const [y, m] = today.split('-').map(Number);
    const pad = (n: number) => String(n).padStart(2, '0');
    if (name === 'month') this.from.set(`${y}-${pad(m)}-01`);
    if (name === 'year') this.from.set(`${y}-01-01`);
    if (name === '12m') this.from.set(`${y - 1}-${pad(m)}-01`);
    if (name === 'last-month') {
      const py = m === 1 ? y - 1 : y;
      const pm = m === 1 ? 12 : m - 1;
      const last = new Date(py, pm, 0).getDate();
      this.from.set(`${py}-${pad(pm)}-01`);
      this.to.set(`${py}-${pad(pm)}-${pad(last)}`);
      this.load();
      return;
    }
    this.to.set(today);
    this.load();
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  rows(key: string): ReportRow[] {
    return this.report()?.groups[key] ?? [];
  }

  label(group: GroupConfig, row: ReportRow): string {
    if (group.first === 'Mes' && /^\d{4}-\d{2}$/.test(row.label)) {
      const [y, m] = row.label.split('-');
      return `${MONTHS[Number(m) - 1]} ${y}`;
    }
    return row.label;
  }

  format(value: number | string | null | undefined, format: Format, currency: string | null): string {
    if (value === null || value === undefined || value === '') return '—';
    if (format === 'money') return formatMoney(value, currency);
    if (format === 'pct') return `${value}%`;
    if (format === 'int') return String(value);
    return formatQuantity(value);
  }

  /** Ancho de la barra relativo al mayor valor positivo de la tabla (por moneda). */
  barWidth(group: GroupConfig, row: ReportRow): number {
    if (!group.bar) return 0;
    const peers = this.rows(group.key).filter((r) => r.currency === row.currency);
    const max = Math.max(...peers.map((r) => Number(r.values[group.bar!] ?? 0)), 0);
    const value = Number(row.values[group.bar] ?? 0);
    return max > 0 && value > 0 ? Math.max(2, Math.round((value / max) * 100)) : 0;
  }

  export(): void {
    const report = this.report();
    if (!report?.rows.length) return;
    downloadCsv(`reporte-${this.config().title.toLowerCase()}-${report.date_from}-a-${report.date_to}.csv`, report.rows);
  }

  exportPdf(): void {
    const report = this.report();
    if (!report) return;
    this.pdfBusy.set(true);
    openBlob(
      this.service.pdf(this.kind(), report.date_from, report.date_to),
      `reporte-${this.config().title.toLowerCase()}-${report.date_from}-a-${report.date_to}.pdf`,
      () => this.error.set('No fue posible generar el PDF.'),
      true,
    );
    setTimeout(() => this.pdfBusy.set(false), 1500);
  }

  exportGroup(group: GroupConfig): void {
    const report = this.report();
    if (!report) return;
    downloadCsv(
      `reporte-${this.config().title.toLowerCase()}-${group.key}-${report.date_from}-a-${report.date_to}.csv`,
      this.rows(group.key).map((row) => ({
        [group.first.toLowerCase()]: this.label(group, row),
        ...(row.currency ? { moneda: row.currency } : {}),
        ...Object.fromEntries(group.columns.map((c) => [c.label.toLowerCase(), row.values[c.key] ?? ''])),
      })),
    );
  }
}
