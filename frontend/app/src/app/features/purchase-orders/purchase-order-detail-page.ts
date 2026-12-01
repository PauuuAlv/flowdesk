import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import {
  PURCHASE_ORDER_STATUS_LABELS,
  PurchaseOrder,
  purchaseOrderPaymentLabel,
} from '../../core/models/purchase-order.models';
import { PurchaseOrderService } from '../../core/services/purchase-order.service';
import { SessionService } from '../../core/services/session.service';
import { PurchaseOrderPayments } from './purchase-order-payments';
import { fractionalQuantityMessage, quantityStep } from '../../core/validators/quantity.validator';

type PendingAction = 'sent' | 'cancelled' | null;

@Component({
  selector: 'app-purchase-order-detail-page',
  imports: [RouterLink, PurchaseOrderPayments],
  templateUrl: './purchase-order-detail-page.html',
  // Mismo diseño que el detalle de cotización, más estados y diálogos propios.
  styleUrls: ['../quotes/quote-detail-page.scss', './purchase-order-status.scss', './purchase-order-detail-page.scss'],
})
export class PurchaseOrderDetailPage {
  private readonly service = inject(PurchaseOrderService);
  private readonly user = inject(SessionService).getUser();
  private readonly id = inject(ActivatedRoute).snapshot.paramMap.get('orderId')!;

  readonly order = signal<PurchaseOrder | null>(null);
  readonly error = signal('');
  readonly notice = signal('');
  readonly busy = signal(false);
  readonly downloading = signal(false);
  readonly confirming = signal<PendingAction>(null);
  readonly receiving = signal(false);
  /** Cantidad a recibir por partida (id → cantidad) en el diálogo de recepción. */
  readonly receiveQuantities = signal<Record<string, number>>({});
  readonly receiveError = signal('');
  /** Diálogo de envío por correo al proveedor. */
  readonly sending = signal(false);
  readonly sendMessage = signal('');
  readonly sendError = signal('');

  readonly canUpdate = this.has(PERMISSIONS.purchaseOrdersUpdate);
  readonly canStatus = this.has(PERMISSIONS.purchaseOrdersStatus);
  readonly canReceive = this.has(PERMISSIONS.purchaseOrdersReceive);
  readonly canViewPayments = this.has(PERMISSIONS.paymentsView);
  readonly paymentLabel = purchaseOrderPaymentLabel;
  readonly quantityStep = quantityStep;

  readonly hasReceived = computed(() =>
    (this.order()?.items ?? []).some((item) => Number(item.received_quantity) > 0),
  );
  readonly receiveTotal = computed(() =>
    Object.values(this.receiveQuantities()).reduce((total, value) => total + (Number(value) || 0), 0),
  );

  constructor() {
    this.service.get(this.id).subscribe({
      next: (order) => this.order.set(order),
      error: () => this.error.set('No fue posible cargar la orden de compra.'),
    });
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  label(order: PurchaseOrder): string {
    return PURCHASE_ORDER_STATUS_LABELS[order.status];
  }

  quantity(value: number | string): string {
    return Number(value).toLocaleString('es-MX', { maximumFractionDigits: 2 });
  }

  confirmStatus(): void {
    const status = this.confirming();
    if (!status) return;
    this.busy.set(true);
    this.error.set('');
    this.service.status(this.id, status).subscribe({
      next: (order) => {
        this.order.set(order);
        this.busy.set(false);
        this.confirming.set(null);
        this.notice.set(status === 'sent' ? 'La orden quedó como enviada.' : 'La orden quedó cancelada.');
      },
      error: () => {
        this.busy.set(false);
        this.confirming.set(null);
        this.error.set('No fue posible cambiar el estado de la orden.');
      },
    });
  }

  openSend(): void {
    this.sendMessage.set('');
    this.sendError.set('');
    this.sending.set(true);
  }

  confirmSend(): void {
    const order = this.order();
    if (!order) return;
    const wasDraft = order.status === 'draft';
    this.busy.set(true);
    this.sendError.set('');
    this.service.send(this.id, this.sendMessage().trim() || null).subscribe({
      next: (updated) => {
        this.order.set(updated);
        this.busy.set(false);
        this.sending.set(false);
        this.notice.set(
          `Se envió la orden a ${updated.supplier_email}` + (wasDraft ? ' y quedó como enviada.' : '.'),
        );
      },
      error: (e: HttpErrorResponse) => {
        this.busy.set(false);
        this.sendError.set(
          e.error?.detail === 'Supplier has no email'
            ? 'El proveedor no tiene correo registrado. Agrégalo en su ficha.'
            : e.status === 502
              ? 'No fue posible enviar el correo. Revisa la configuración de correo e intenta de nuevo.'
              : 'No fue posible enviar la orden.',
        );
      },
    });
  }

  /** Abre la recepción proponiendo recibir todo lo pendiente. */
  openReceive(): void {
    const order = this.order();
    if (!order) return;
    const quantities: Record<string, number> = {};
    for (const item of order.items) quantities[item.id] = Number(item.pending_quantity);
    this.receiveQuantities.set(quantities);
    this.receiveError.set('');
    this.receiving.set(true);
  }

  setReceiveQuantity(itemId: string, event: Event): void {
    const value = Number((event.target as HTMLInputElement).value);
    this.receiveQuantities.update((current) => ({ ...current, [itemId]: value }));
  }

  confirmReceive(): void {
    const order = this.order();
    if (!order) return;
    const lines = [];
    for (const item of order.items) {
      const quantity = Number(this.receiveQuantities()[item.id] || 0);
      if (!item.allows_fractions && !Number.isInteger(quantity)) {
        this.receiveError.set(`"${item.description}" se recibe en unidades completas: usa un número entero.`);
        return;
      }
      if (quantity < 0 || quantity > Number(item.pending_quantity)) {
        this.receiveError.set(`En "${item.description}" solo quedan ${this.quantity(item.pending_quantity)} por recibir.`);
        return;
      }
      if (quantity > 0) lines.push({ item_id: item.id, quantity });
    }
    if (!lines.length) {
      this.receiveError.set('Indica al menos una cantidad recibida.');
      return;
    }
    this.busy.set(true);
    this.service.receive(this.id, lines).subscribe({
      next: (updated) => {
        this.order.set(updated);
        this.busy.set(false);
        this.receiving.set(false);
        this.notice.set(
          updated.status === 'received'
            ? 'Recepción registrada: la orden quedó completa.'
            : 'Recepción parcial registrada.',
        );
      },
      error: (e: HttpErrorResponse) => {
        this.busy.set(false);
        this.receiveError.set(
          fractionalQuantityMessage(e) ??
          (e.error?.detail?.code === 'RECEIVED_EXCEEDS_PENDING'
            ? `En "${e.error.detail.item}" solo quedan ${e.error.detail.pending} por recibir.`
            : 'No fue posible registrar la recepción.'),
        );
      },
    });
  }

  download(): void {
    this.downloading.set(true);
    this.service.pdf(this.id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `${this.order()?.folio ?? 'orden-compra'}.pdf`;
        link.click();
        URL.revokeObjectURL(url);
        this.downloading.set(false);
      },
      error: () => {
        this.error.set('No fue posible generar el PDF.');
        this.downloading.set(false);
      },
    });
  }

  private has(code: (typeof PERMISSIONS)[keyof typeof PERMISSIONS]): boolean {
    return Boolean(this.user?.permissions?.includes(code));
  }
}
