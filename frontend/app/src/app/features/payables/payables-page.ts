import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import {
  dueLabel,
  ORDER_PAYMENT_STATUS_LABELS,
  PAYMENT_METHOD_LABELS,
  PayableOrder,
  PayablesSummary,
  SupplierPayment,
} from '../../core/models/payment.models';
import { SupplierPaymentService } from '../../core/services/supplier-payment.service';
import { ComboOption } from '../../shared/ui/combobox/combobox';
import { MultiSelect } from '../../shared/ui/multi-select/multi-select';

type Tab = 'pending' | 'history';
type DueFilter = 'overdue' | 'week' | 'later';

/** Cuentas por pagar: lo que se debe a proveedores y el historial de pagos. */
@Component({
  selector: 'app-payables-page',
  imports: [RouterLink, MultiSelect, DataTransfer],
  templateUrl: './payables-page.html',
  styleUrl: './payables-page.scss',
})
export class PayablesPage {
  private readonly service = inject(SupplierPaymentService);

  readonly tab = signal<Tab>('pending');
  readonly loading = signal(true);
  readonly error = signal('');
  readonly orders = signal<PayableOrder[]>([]);
  readonly summary = signal<PayablesSummary[]>([]);
  readonly payments = signal<SupplierPayment[]>([]);
  readonly historyLoaded = signal(false);
  readonly suppliers = signal<string[]>([]);
  readonly dueFilter = signal<string[]>([]);
  readonly statusLabels = ORDER_PAYMENT_STATUS_LABELS;
  readonly methodLabels = PAYMENT_METHOD_LABELS;
  readonly dueLabel = dueLabel;
  readonly dueOptions: ComboOption[] = [
    { value: 'overdue', label: 'Vencidas' },
    { value: 'week', label: 'Vencen en 7 días' },
    { value: 'later', label: 'Vencen después' },
  ];

  /** Proveedores con saldo o con pagos registrados. */
  readonly supplierOptions = computed<ComboOption[]>(() => {
    const map = new Map<string, string>();
    for (const o of this.orders()) map.set(o.supplier_id, o.supplier_name);
    for (const p of this.payments()) map.set(p.supplier_id, p.supplier_name);
    return [...map]
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label, 'es', { sensitivity: 'base' }));
  });

  readonly visibleOrders = computed(() => {
    const suppliers = this.suppliers();
    const due = this.dueFilter() as DueFilter[];
    return this.orders().filter((o) => {
      const bucket: DueFilter = o.days_to_due < 0 ? 'overdue' : o.days_to_due <= 7 ? 'week' : 'later';
      return (!suppliers.length || suppliers.includes(o.supplier_id)) && (!due.length || due.includes(bucket));
    });
  });

  readonly visiblePayments = computed(() => {
    const suppliers = this.suppliers();
    return this.payments().filter((p) => !suppliers.length || suppliers.includes(p.supplier_id));
  });

  constructor() {
    this.load();
  }

  load(): void {
    this.service.payables().subscribe({
      next: (data) => {
        this.orders.set(data.orders);
        this.summary.set(data.summary);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar las cuentas por pagar.');
      },
    });
  }

  /** Tras importar pagos se recargan saldos e historial. */
  reloadAll(): void {
    this.historyLoaded.set(false);
    this.load();
    if (this.tab() === 'history') this.showTab('history');
  }

  showTab(tab: Tab): void {
    this.tab.set(tab);
    if (tab === 'history' && !this.historyLoaded()) {
      this.service.history().subscribe({
        next: (payments) => {
          this.payments.set(payments);
          this.historyLoaded.set(true);
        },
        error: () => this.error.set('No fue posible consultar el historial de pagos.'),
      });
    }
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  openReceipt(payment: SupplierPayment): void {
    this.service.openReceipt(payment, () => this.error.set('No fue posible abrir el comprobante.'));
  }

  dueClass(order: PayableOrder): string {
    return order.days_to_due < 0 ? 'overdue' : order.days_to_due <= 7 ? 'soon' : '';
  }
}
