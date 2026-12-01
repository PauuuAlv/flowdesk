import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import {
  PURCHASE_ORDER_STATUS_LABELS,
  PURCHASE_ORDER_STATUS_OPTIONS,
  PurchaseOrder,
  PurchaseOrderStatus,
} from '../../core/models/purchase-order.models';
import { PurchaseOrderService } from '../../core/services/purchase-order.service';
import { SessionService } from '../../core/services/session.service';
import { ComboOption } from '../../shared/ui/combobox/combobox';
import { MultiSelect } from '../../shared/ui/multi-select/multi-select';
import { ORDER_PAYMENT_STATUS_LABELS } from '../../core/models/payment.models';

@Component({
  selector: 'app-purchase-order-list-page',
  imports: [RouterLink, MultiSelect, DataTransfer],
  templateUrl: './purchase-order-list-page.html',
  // Mismo diseño de lista que las cotizaciones, más los colores de sus estados.
  styleUrls: ['../quotes/quote-list-page.scss', './purchase-order-status.scss'],
})
export class PurchaseOrderListPage {
  private readonly service = inject(PurchaseOrderService);
  private readonly user = inject(SessionService).getUser();

  readonly items = signal<PurchaseOrder[]>([]);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly search = signal('');
  readonly statuses = signal<string[]>([]);
  readonly suppliers = signal<string[]>([]);
  readonly statusOptions = PURCHASE_ORDER_STATUS_OPTIONS;
  readonly canCreate = this.has(PERMISSIONS.purchaseOrdersCreate);
  readonly canUpdate = this.has(PERMISSIONS.purchaseOrdersUpdate);

  readonly supplierOptions = computed<ComboOption[]>(() => {
    const map = new Map<string, string>();
    for (const x of this.items()) map.set(x.supplier_id, x.supplier_name);
    return [...map]
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label, 'es', { sensitivity: 'base' }));
  });

  readonly visible = computed(() => {
    const term = this.search().trim().toLowerCase();
    const statuses = this.statuses();
    const suppliers = this.suppliers();
    return this.items().filter((x) => {
      const text = [x.folio, x.supplier_name, x.quote_folio, x.client_name, x.owner_name]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return (
        (!term || text.includes(term)) &&
        (!statuses.length || statuses.includes(x.status)) &&
        (!suppliers.length || suppliers.includes(x.supplier_id))
      );
    });
  });

  readonly hasFilters = computed(
    () => Boolean(this.search().trim()) || this.statuses().length > 0 || this.suppliers().length > 0,
  );

  constructor() {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.service.list().subscribe({
      next: (items) => {
        this.items.set(items);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar las órdenes de compra.');
      },
    });
  }

  setSearch(event: Event): void {
    this.search.set((event.target as HTMLInputElement).value);
  }

  clearFilters(): void {
    this.search.set('');
    this.statuses.set([]);
    this.suppliers.set([]);
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  /** "Pagada", "Pago parcial", "Vencida hace N días"… */
  paymentLabel(order: PurchaseOrder): string {
    if (order.payment_status !== 'paid' && order.days_overdue > 0) {
      return `Pago vencido (${order.days_overdue} ${order.days_overdue === 1 ? 'día' : 'días'})`;
    }
    return ORDER_PAYMENT_STATUS_LABELS[order.payment_status];
  }

  label(status: PurchaseOrderStatus): string {
    return PURCHASE_ORDER_STATUS_LABELS[status];
  }

  private has(code: (typeof PERMISSIONS)[keyof typeof PERMISSIONS]): boolean {
    return Boolean(this.user?.permissions?.includes(code));
  }
}
