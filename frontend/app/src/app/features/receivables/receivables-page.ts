import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import {
  ClientPayment,
  COLLECTION_STATUS_LABELS,
  QuoteCollection,
  ReceivablesSummary,
  termsLabel,
} from '../../core/models/collection.models';
import { formatMoney } from '../../core/models/currency.models';
import { downloadCsv } from '../../core/models/operations.models';
import { dueLabel, localToday, PAYMENT_METHOD_LABELS } from '../../core/models/payment.models';
import { CollectionService } from '../../core/services/collection.service';
import { openBlob } from '../../core/services/operations.service';
import { ComboOption } from '../../shared/ui/combobox/combobox';
import { MultiSelect } from '../../shared/ui/multi-select/multi-select';

type Tab = 'pending' | 'history';
type DueFilter = 'overdue' | 'week' | 'later' | 'on_delivery';

/** Cuentas por cobrar: lo que deben los clientes por sus ventas y los cobros recibidos. */
@Component({
  selector: 'app-receivables-page',
  imports: [RouterLink, MultiSelect, DataTransfer],
  templateUrl: './receivables-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss'],
})
export class ReceivablesPage {
  private readonly service = inject(CollectionService);

  readonly tab = signal<Tab>('pending');
  readonly loading = signal(true);
  readonly error = signal('');
  readonly sales = signal<QuoteCollection[]>([]);
  readonly summary = signal<ReceivablesSummary[]>([]);
  readonly payments = signal<ClientPayment[]>([]);
  readonly historyLoaded = signal(false);
  readonly clients = signal<string[]>([]);
  readonly dueFilter = signal<string[]>([]);
  readonly statusLabels = COLLECTION_STATUS_LABELS;
  readonly methodLabels = PAYMENT_METHOD_LABELS;
  readonly terms = termsLabel;
  readonly dueOptions: ComboOption[] = [
    { value: 'overdue', label: 'Vencidas' },
    { value: 'week', label: 'Vencen en 7 días' },
    { value: 'later', label: 'Vencen después' },
    { value: 'on_delivery', label: 'Se cobran al entregar' },
  ];

  readonly clientOptions = computed<ComboOption[]>(() => {
    const map = new Map<string, string>();
    for (const s of this.sales()) map.set(s.client_id, s.client_name);
    for (const p of this.payments()) map.set(p.client_id, p.client_name);
    return [...map].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label, 'es'));
  });

  readonly visibleSales = computed(() => {
    const clients = this.clients();
    const due = this.dueFilter() as DueFilter[];
    return this.sales().filter((s) => {
      const bucket: DueFilter =
        s.days_to_due === null ? 'on_delivery' : s.days_to_due < 0 ? 'overdue' : s.days_to_due <= 7 ? 'week' : 'later';
      return (!clients.length || clients.includes(s.client_id)) && (!due.length || due.includes(bucket));
    });
  });

  readonly visiblePayments = computed(() => {
    const clients = this.clients();
    return this.payments().filter((p) => !clients.length || clients.includes(p.client_id));
  });

  constructor() {
    this.load();
  }

  load(): void {
    this.service.receivables().subscribe({
      next: (data) => {
        this.sales.set(data.sales);
        this.summary.set(data.summary);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar las cuentas por cobrar.');
      },
    });
  }

  /** Tras importar cobros se recargan saldos e historial. */
  reloadAll(): void {
    this.historyLoaded.set(false);
    this.load();
    if (this.tab() === 'history') this.showTab('history');
  }

  showTab(tab: Tab): void {
    this.tab.set(tab);
    if (tab === 'history' && !this.historyLoaded()) {
      this.service.history().subscribe({
        next: (rows) => {
          this.payments.set(rows);
          this.historyLoaded.set(true);
        },
        error: () => this.error.set('No fue posible consultar el historial de cobros.'),
      });
    }
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  dueText(s: QuoteCollection): string {
    return s.days_to_due === null ? 'Se cobra al entregar' : dueLabel(s.days_to_due);
  }

  rowClass(s: QuoteCollection): string {
    if (s.days_to_due === null) return '';
    return s.days_to_due < 0 ? 'highlight overdue' : '';
  }

  openReceipt(p: ClientPayment): void {
    openBlob(this.service.receipt(p.quote_id, p.id), p.receipt_filename ?? 'comprobante', () =>
      this.error.set('No fue posible abrir el comprobante.'),
    );
  }

  export(): void {
    if (this.tab() === 'pending') {
      downloadCsv(
        `cuentas-por-cobrar-${localToday()}.csv`,
        this.visibleSales().map((s) => ({
          venta: s.quote_folio, cliente: s.client_name, vendedor: s.owner_name, condiciones: termsLabel(s.payment_terms, s.credit_days),
          vencimiento: s.due_date ?? 'al entregar', moneda: s.currency, total: s.total, cobrado: s.collected, saldo: s.balance,
          estado: COLLECTION_STATUS_LABELS[s.status],
        })),
      );
    } else {
      downloadCsv(
        `cobros-${localToday()}.csv`,
        this.visiblePayments().map((p) => ({
          fecha: p.payment_date, venta: p.quote_folio, cliente: p.client_name, moneda: p.currency, monto: p.amount,
          metodo: PAYMENT_METHOD_LABELS[p.method], referencia: p.reference ?? '', estado: p.status === 'voided' ? 'anulado' : 'aplicado',
        })),
      );
    }
  }
}
