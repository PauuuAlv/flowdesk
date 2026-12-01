import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, input, OnInit, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import {
  PURCHASE_ORDER_STATUS_LABELS,
  PurchaseOrder,
  PurchaseOrderStatus,
} from '../../core/models/purchase-order.models';
import { PurchaseOrderService } from '../../core/services/purchase-order.service';
import { SessionService } from '../../core/services/session.service';

/**
 * Órdenes de compra de una cotización aceptada: las muestra y permite
 * generarlas (una por proveedor, con el costo más conveniente de cada producto).
 */
@Component({
  selector: 'app-quote-purchase-orders',
  imports: [RouterLink],
  templateUrl: './quote-purchase-orders.html',
  styleUrl: './quote-purchase-orders.scss',
})
export class QuotePurchaseOrders implements OnInit {
  private readonly service = inject(PurchaseOrderService);
  private readonly user = inject(SessionService).getUser();

  readonly quoteId = input.required<string>();

  readonly orders = signal<PurchaseOrder[]>([]);
  readonly loading = signal(true);
  readonly generating = signal(false);
  readonly error = signal('');
  readonly unassigned = signal<string[]>([]);
  readonly notice = signal('');
  readonly canCreate = Boolean(this.user?.permissions?.includes(PERMISSIONS.purchaseOrdersCreate));

  /** Solo se generan si no hay órdenes vigentes (las canceladas no cuentan). */
  readonly canGenerate = computed(
    () => this.canCreate && !this.orders().some((order) => order.status !== 'cancelled'),
  );

  ngOnInit(): void {
    this.load();
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  label(status: PurchaseOrderStatus): string {
    return PURCHASE_ORDER_STATUS_LABELS[status];
  }

  generate(): void {
    this.generating.set(true);
    this.error.set('');
    this.unassigned.set([]);
    this.service.generateFromQuote(this.quoteId()).subscribe({
      next: (result) => {
        this.generating.set(false);
        this.unassigned.set(result.unassigned);
        const count = result.orders.length;
        this.notice.set(
          count === 1 ? 'Se generó 1 orden en borrador.' : `Se generaron ${count} órdenes en borrador, una por proveedor.`,
        );
        this.load();
      },
      error: (e: HttpErrorResponse) => {
        this.generating.set(false);
        const detail = e.error?.detail;
        if (detail?.code === 'NOTHING_TO_ORDER') {
          this.unassigned.set(detail.unassigned ?? []);
          this.error.set(
            'Ningún concepto tiene un proveedor ligado. Liga proveedores a los productos o crea la orden a mano.',
          );
        } else {
          this.error.set('No fue posible generar las órdenes de compra.');
        }
      },
    });
  }

  private load(): void {
    this.loading.set(true);
    this.service.list({ quoteId: this.quoteId() }).subscribe({
      next: (orders) => {
        this.orders.set(orders);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar las órdenes de compra.');
      },
    });
  }
}
