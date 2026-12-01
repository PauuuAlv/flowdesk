import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, input, OnInit, signal } from '@angular/core';
import { catchError, Observable, of, switchMap } from 'rxjs';

import {
  ClientPayment,
  COLLECTION_STATUS_LABELS,
  QuoteCollection,
  termsLabel,
} from '../../core/models/collection.models';
import { formatMoney } from '../../core/models/currency.models';
import {
  dueLabel,
  fileSizeLabel,
  localToday,
  PAYMENT_METHOD_LABELS,
  PaymentMethod,
  RECEIPT_ACCEPT,
  receiptFileError,
} from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { CollectionService } from '../../core/services/collection.service';
import { openBlob } from '../../core/services/operations.service';
import { SessionService } from '../../core/services/session.service';

/** Cobros de una venta (cotización aceptada): saldo, vencimiento, registro y anulación. */
@Component({
  selector: 'app-quote-collections',
  templateUrl: './quote-collections.html',
  styleUrl: '../purchase-orders/purchase-order-payments.scss',
})
export class QuoteCollections implements OnInit {
  private readonly service = inject(CollectionService);
  private readonly permissions = inject(SessionService).getUser()?.permissions ?? [];

  readonly quoteId = input.required<string>();

  readonly canView = this.permissions.includes(PERMISSIONS.collectionsView);
  readonly canCreate = this.permissions.includes(PERMISSIONS.collectionsCreate);
  readonly canVoid = this.permissions.includes(PERMISSIONS.collectionsVoid);
  readonly methodLabels = PAYMENT_METHOD_LABELS;
  readonly methods = Object.entries(PAYMENT_METHOD_LABELS) as [PaymentMethod, string][];
  readonly statusLabels = COLLECTION_STATUS_LABELS;
  readonly terms = termsLabel;
  readonly receiptAccept = RECEIPT_ACCEPT;
  readonly sizeLabel = fileSizeLabel;

  readonly state = signal<QuoteCollection | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly formError = signal('');
  readonly registering = signal(false);
  readonly date = signal(localToday());
  readonly amount = signal(0);
  readonly method = signal<PaymentMethod>('transfer');
  readonly reference = signal('');
  readonly notes = signal('');
  readonly receiptFile = signal<File | null>(null);
  readonly voiding = signal<ClientPayment | null>(null);
  readonly voidReason = signal('');

  readonly dueText = computed(() => {
    const s = this.state();
    if (!s || s.status === 'paid') return 'Cobrada';
    if (s.days_to_due === null) return 'Vence al entregar';
    return dueLabel(s.days_to_due);
  });

  ngOnInit(): void {
    if (this.canView) this.load();
  }

  private load(): void {
    this.service.forQuote(this.quoteId()).subscribe({
      next: (s) => this.state.set(s),
      error: () => this.error.set('No fue posible consultar los cobros.'),
    });
  }

  money(value: number | string): string {
    return formatMoney(value, this.state()?.currency);
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  openRegister(): void {
    this.date.set(localToday());
    this.amount.set(Number(this.state()?.balance ?? 0));
    this.method.set('transfer');
    this.reference.set('');
    this.notes.set('');
    this.receiptFile.set(null);
    this.formError.set('');
    this.registering.set(true);
  }

  pickReceipt(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    if (!file) return this.receiptFile.set(null);
    const problem = receiptFileError(file);
    this.formError.set(problem);
    this.receiptFile.set(problem ? null : file);
    if (problem) input.value = '';
  }

  confirmRegister(): void {
    const amount = Number(this.amount());
    const balance = Number(this.state()?.balance ?? 0);
    if (!this.date() || !(amount > 0)) return this.formError.set('Indica la fecha y un monto mayor que 0.');
    if (amount > balance) return this.formError.set(`El monto no puede ser mayor que el saldo (${this.money(balance)}).`);
    const file = this.receiptFile();
    this.busy.set(true);
    this.formError.set('');
    this.service
      .create(this.quoteId(), {
        payment_date: this.date(),
        amount,
        method: this.method(),
        reference: this.reference().trim() || null,
        notes: this.notes().trim() || null,
      })
      .pipe(
        switchMap((state): Observable<QuoteCollection> => {
          const created = file ? [...state.payments].reverse().find((p) => p.status === 'applied' && !p.receipt_filename) : null;
          return created ? this.service.uploadReceipt(this.quoteId(), created.id, file!).pipe(catchError(() => of(state))) : of(state);
        }),
      )
      .subscribe({
        next: (state) => {
          this.busy.set(false);
          this.registering.set(false);
          this.state.set(state);
        },
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          const detail = e.error?.detail;
          this.formError.set(
            detail?.code === 'PAYMENT_EXCEEDS_BALANCE'
              ? `El monto excede el saldo pendiente (${this.money(detail.balance)}).`
              : detail?.message ?? 'No fue posible registrar el cobro.',
          );
        },
      });
  }

  openVoid(payment: ClientPayment): void {
    this.voidReason.set('');
    this.formError.set('');
    this.voiding.set(payment);
  }

  confirmVoid(): void {
    const payment = this.voiding();
    if (!payment) return;
    if (this.voidReason().trim().length < 3) return this.formError.set('Escribe el motivo de la anulación.');
    this.busy.set(true);
    this.service.void(this.quoteId(), payment.id, this.voidReason().trim()).subscribe({
      next: (state) => {
        this.busy.set(false);
        this.voiding.set(null);
        this.state.set(state);
      },
      error: (e: HttpErrorResponse) => {
        this.busy.set(false);
        this.formError.set(e.error?.detail?.message ?? 'No fue posible anular el cobro.');
      },
    });
  }

  attachReceipt(payment: ClientPayment, event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    const problem = receiptFileError(file);
    if (problem) return this.error.set(problem);
    this.service.uploadReceipt(this.quoteId(), payment.id, file).subscribe({
      next: (state) => this.state.set(state),
      error: () => this.error.set('No fue posible adjuntar el comprobante.'),
    });
  }

  openReceipt(payment: ClientPayment): void {
    openBlob(this.service.receipt(this.quoteId(), payment.id), payment.receipt_filename ?? 'comprobante', () =>
      this.error.set('No fue posible abrir el comprobante.'),
    );
  }
}
