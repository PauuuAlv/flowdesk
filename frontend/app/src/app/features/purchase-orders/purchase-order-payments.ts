import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, input, OnInit, output, signal } from '@angular/core';
import { catchError, map, Observable, of, switchMap } from 'rxjs';

import { formatMoney } from '../../core/models/currency.models';
import {
  dueLabel,
  fileSizeLabel,
  localToday,
  ORDER_PAYMENT_STATUS_LABELS,
  PAYMENT_METHOD_LABELS,
  PaymentMethod,
  RECEIPT_ACCEPT,
  receiptFileError,
  SupplierPayment,
} from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { PurchaseOrder, purchaseOrderPaymentLabel } from '../../core/models/purchase-order.models';
import { PurchaseOrderService } from '../../core/services/purchase-order.service';
import { SessionService } from '../../core/services/session.service';
import { SupplierPaymentService } from '../../core/services/supplier-payment.service';

/** Pagos de una orden de compra: saldo, vencimiento, registro y anulación. */
@Component({
  selector: 'app-purchase-order-payments',
  templateUrl: './purchase-order-payments.html',
  styleUrl: './purchase-order-payments.scss',
})
export class PurchaseOrderPayments implements OnInit {
  private readonly service = inject(SupplierPaymentService);
  private readonly orders = inject(PurchaseOrderService);
  private readonly user = inject(SessionService).getUser();

  readonly order = input.required<PurchaseOrder>();
  /** La orden con su saldo actualizado tras registrar o anular un pago. */
  readonly changed = output<PurchaseOrder>();

  readonly payments = signal<SupplierPayment[]>([]);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly canCreate = this.has(PERMISSIONS.paymentsCreate);
  readonly canVoid = this.has(PERMISSIONS.paymentsVoid);
  readonly methodLabels = PAYMENT_METHOD_LABELS;
  readonly methods = Object.entries(PAYMENT_METHOD_LABELS) as [PaymentMethod, string][];
  readonly statusLabels = ORDER_PAYMENT_STATUS_LABELS;
  readonly paymentTerms = purchaseOrderPaymentLabel;
  readonly receiptAccept = RECEIPT_ACCEPT;
  readonly sizeLabel = fileSizeLabel;
  /** Pago al que se le está subiendo o quitando el comprobante. */
  readonly receiptBusy = signal<string | null>(null);

  // Diálogo de registro.
  readonly registering = signal(false);
  readonly date = signal(localToday());
  readonly amount = signal(0);
  readonly method = signal<PaymentMethod>('transfer');
  readonly reference = signal('');
  readonly notes = signal('');
  readonly receiptFile = signal<File | null>(null);
  readonly formError = signal('');

  // Diálogo de anulación.
  readonly voiding = signal<SupplierPayment | null>(null);
  readonly voidReason = signal('');

  /** Solo se paga una orden enviada o recibida con saldo. */
  readonly canPay = computed(() => this.order().payment_status !== 'not_payable' && Number(this.order().balance) > 0);
  readonly dueText = computed(() => {
    const order = this.order();
    if (order.payment_status === 'paid') return 'Pagada';
    const today = new Date(`${localToday()}T12:00:00`).getTime();
    const due = new Date(`${order.due_date}T12:00:00`).getTime();
    return dueLabel(Math.round((due - today) / 86_400_000));
  });

  ngOnInit(): void {
    this.load();
  }

  money(value: number | string): string {
    return formatMoney(value, this.order().currency);
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  openRegister(): void {
    this.date.set(localToday());
    this.amount.set(Number(this.order().balance));
    this.method.set('transfer');
    this.reference.set('');
    this.notes.set('');
    this.receiptFile.set(null);
    this.formError.set('');
    this.registering.set(true);
  }

  confirmRegister(): void {
    const amount = Number(this.amount());
    const balance = Number(this.order().balance);
    if (!this.date() || !(amount > 0)) {
      this.formError.set('Indica la fecha y un monto mayor que 0.');
      return;
    }
    if (amount > balance) {
      this.formError.set(`El monto no puede ser mayor que el saldo (${this.money(balance)}).`);
      return;
    }
    const file = this.receiptFile();
    this.busy.set(true);
    this.formError.set('');
    let receiptFailed = false;
    this.service
      .create(this.order().id, {
        payment_date: this.date(),
        amount,
        method: this.method(),
        reference: this.reference().trim() || null,
        notes: this.notes().trim() || null,
      })
      .pipe(
        // El pago ya quedó registrado aunque falle el comprobante: se avisa y
        // se puede adjuntar después desde la lista.
        switchMap((payment): Observable<unknown> =>
          file
            ? this.service.uploadReceipt(this.order().id, payment.id, file).pipe(
                catchError(() => {
                  receiptFailed = true;
                  return of(null);
                }),
              )
            : of(null),
        ),
        switchMap(() => this.orders.get(this.order().id)),
      )
      .subscribe({
        next: (order) => {
          this.busy.set(false);
          this.registering.set(false);
          this.changed.emit(order);
          this.load();
          if (receiptFailed) {
            this.error.set('El pago se registró, pero no fue posible adjuntar el comprobante. Intenta adjuntarlo de nuevo.');
          }
        },
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          const detail = e.error?.detail;
          this.formError.set(
            detail?.code === 'PAYMENT_EXCEEDS_BALANCE'
              ? `El monto excede el saldo pendiente (${this.money(detail.balance)}).`
              : e.status === 409
                ? 'Esta orden ya no admite pagos.'
                : 'No fue posible registrar el pago.',
          );
        },
      });
  }

  confirmVoid(): void {
    const payment = this.voiding();
    const reason = this.voidReason().trim();
    if (!payment) return;
    if (reason.length < 3) {
      this.formError.set('Escribe el motivo de la anulación.');
      return;
    }
    this.busy.set(true);
    this.formError.set('');
    this.service
      .void(this.order().id, payment.id, reason)
      .pipe(switchMap(() => this.orders.get(this.order().id)))
      .subscribe({
        next: (order) => {
          this.busy.set(false);
          this.voiding.set(null);
          this.changed.emit(order);
          this.load();
        },
        error: () => {
          this.busy.set(false);
          this.formError.set('No fue posible anular el pago.');
        },
      });
  }

  pickReceipt(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    if (!file) {
      this.receiptFile.set(null);
      return;
    }
    const problem = receiptFileError(file);
    this.formError.set(problem);
    this.receiptFile.set(problem ? null : file);
    if (problem) input.value = '';
  }

  /** Adjunta (o reemplaza) el comprobante de un pago ya registrado. */
  attachReceipt(payment: SupplierPayment, event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    const problem = receiptFileError(file);
    if (problem) {
      this.error.set(problem);
      return;
    }
    this.error.set('');
    this.receiptBusy.set(payment.id);
    this.service.uploadReceipt(this.order().id, payment.id, file).subscribe({
      next: (updated) => {
        this.receiptBusy.set(null);
        this.payments.update((items) => items.map((item) => (item.id === updated.id ? updated : item)));
      },
      error: (e: HttpErrorResponse) => {
        this.receiptBusy.set(null);
        this.error.set(
          e.status === 413
            ? 'El comprobante no puede pesar más de 10 MB.'
            : e.status === 415 || e.status === 422
              ? 'El archivo no es un PDF o una imagen válida.'
              : 'No fue posible adjuntar el comprobante.',
        );
      },
    });
  }

  openReceipt(payment: SupplierPayment): void {
    this.service.openReceipt(payment, () => this.error.set('No fue posible abrir el comprobante.'));
  }

  removeReceipt(payment: SupplierPayment): void {
    if (!confirm(`¿Quitar el comprobante "${payment.receipt_filename}" de este pago?`)) return;
    this.receiptBusy.set(payment.id);
    this.service
      .deleteReceipt(this.order().id, payment.id)
      .pipe(map(() => ({ ...payment, receipt_filename: null, receipt_content_type: null, receipt_size: null })))
      .subscribe({
        next: (updated) => {
          this.receiptBusy.set(null);
          this.payments.update((items) => items.map((item) => (item.id === updated.id ? updated : item)));
        },
        error: () => {
          this.receiptBusy.set(null);
          this.error.set('No fue posible quitar el comprobante.');
        },
      });
  }

  openVoid(payment: SupplierPayment): void {
    this.voidReason.set('');
    this.formError.set('');
    this.voiding.set(payment);
  }

  private load(): void {
    this.service.forOrder(this.order().id).subscribe({
      next: (payments) => {
        this.payments.set(payments);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar los pagos.');
      },
    });
  }

  private has(code: (typeof PERMISSIONS)[keyof typeof PERMISSIONS]): boolean {
    return Boolean(this.user?.permissions?.includes(code));
  }
}
