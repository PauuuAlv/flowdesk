import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

import {
  Delivery,
  DELIVERY_STATUS_LABELS,
  DeliveryEvidence,
  EVIDENCE_KIND_LABELS,
  EvidenceKind,
  formatQuantity,
} from '../../core/models/operations.models';
import { fileSizeLabel, RECEIPT_ACCEPT, receiptFileError } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { DeliveryService, openBlob } from '../../core/services/operations.service';
import { CollectionService } from '../../core/services/collection.service';
import { COLLECTION_STATUS_LABELS, QuoteCollection } from '../../core/models/collection.models';
import { formatMoney } from '../../core/models/currency.models';
import { SessionService } from '../../core/services/session.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';

type Dialog = 'deliver' | 'cancel' | 'edit' | null;
interface EditForm {
  scheduled_date: string;
  owner_user_id: string;
  address: string;
  contact_name: string;
  contact_phone: string;
  notes: string;
}

/** Detalle de una entrega: avance, entrega con quien recibe, evidencias y remisión. */
@Component({
  selector: 'app-delivery-detail-page',
  imports: [RouterLink, Combobox],
  templateUrl: './delivery-detail-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './delivery-detail-page.scss'],
})
export class DeliveryDetailPage {
  private readonly service = inject(DeliveryService);
  private readonly user = inject(SessionService).getUser();
  private readonly id = inject(ActivatedRoute).snapshot.paramMap.get('deliveryId') ?? '';

  readonly canUpdate = Boolean(this.user?.permissions?.includes(PERMISSIONS.deliveriesUpdate));
  readonly statusLabels = DELIVERY_STATUS_LABELS;
  readonly kindLabels = EVIDENCE_KIND_LABELS;
  readonly kinds = Object.entries(EVIDENCE_KIND_LABELS) as [EvidenceKind, string][];
  readonly accept = RECEIPT_ACCEPT;
  readonly qty = formatQuantity;
  readonly size = fileSizeLabel;

  readonly delivery = signal<Delivery | null>(null);
  /** Estado de cobro de la venta de esta entrega (si se tiene permiso). */
  readonly collection = signal<QuoteCollection | null>(null);
  readonly collectionLabels = COLLECTION_STATUS_LABELS;
  private readonly collections = inject(CollectionService);
  readonly canCollections = Boolean(this.user?.permissions?.includes(PERMISSIONS.collectionsView));
  readonly loading = signal(true);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly dialog = signal<Dialog>(null);
  readonly formError = signal('');
  readonly assignees = signal<{ id: string; name: string }[]>([]);

  readonly receivedBy = signal('');
  readonly deliverNotes = signal('');
  readonly cancelReason = signal('');
  readonly edit = signal<EditForm>({ scheduled_date: '', owner_user_id: '', address: '', contact_name: '', contact_phone: '', notes: '' });

  readonly evidenceKind = signal<EvidenceKind>('photo');
  readonly evidenceNotes = signal('');
  readonly uploading = signal(false);

  readonly isOpen = computed(() => ['scheduled', 'in_transit'].includes(this.delivery()?.status ?? ''));
  readonly shortages = computed(() =>
    (this.delivery()?.items ?? []).filter((i) => i.tracks_stock && Number(i.quantity) > Number(i.stock_available ?? 0)),
  );
  readonly canCreatePurchaseOrders = Boolean(this.user?.permissions?.includes(PERMISSIONS.purchaseOrdersCreate));
  /** Query params para abrir una orden de compra precargada con lo que falta. */
  readonly shortageOrderParams = computed(() => {
    const d = this.delivery();
    if (!d) return null;
    const faltantes = this.shortages()
      .map((i) => {
        const missing = Number(i.quantity) - Math.max(Number(i.stock_available ?? 0), 0);
        return `${i.quote_item_id}:${i.allows_fractions ? +missing.toFixed(2) : Math.ceil(missing)}`;
      })
      .join(',');
    return { cotizacion: d.quote_id, faltantes };
  });
  readonly ownerOptions = computed<ComboOption[]>(() => this.assignees().map((u) => ({ value: u.id, label: u.name })));

  constructor() {
    this.load();
  }

  load(): void {
    this.service.get(this.id).subscribe({
      next: (delivery) => {
        this.delivery.set(delivery);
        this.loading.set(false);
        if (this.canCollections) {
          this.collections.forQuote(delivery.quote_id).subscribe({ next: (c) => this.collection.set(c), error: () => undefined });
        }
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar la entrega.');
      },
    });
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  deliveredAt(value: string | null): string {
    return value ? new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '';
  }

  open(dialog: Dialog): void {
    const d = this.delivery();
    this.formError.set('');
    if (dialog === 'deliver') {
      this.receivedBy.set(d?.contact_name ?? '');
      this.deliverNotes.set('');
    }
    if (dialog === 'cancel') this.cancelReason.set('');
    if (dialog === 'edit' && d) {
      if (!this.assignees().length) this.service.assignees().subscribe({ next: (rows) => this.assignees.set(rows) });
      this.edit.set({
        scheduled_date: d.scheduled_date,
        owner_user_id: d.owner_user_id,
        address: d.address ?? '',
        contact_name: d.contact_name ?? '',
        contact_phone: d.contact_phone ?? '',
        notes: d.notes ?? '',
      });
    }
    this.dialog.set(dialog);
  }

  setEdit(field: keyof EditForm, value: string): void {
    this.edit.update((current) => ({ ...current, [field]: value }));
  }

  private done(delivery: Delivery): void {
    this.busy.set(false);
    this.dialog.set(null);
    this.delivery.set(delivery);
  }

  private failed(e: HttpErrorResponse, fallback: string): void {
    this.busy.set(false);
    const detail = e.error?.detail;
    this.formError.set(
      detail?.code === 'INSUFFICIENT_STOCK'
        ? `No hay existencias suficientes de «${detail.product}»: hay ${this.qty(detail.available)} y se necesitan ${this.qty(detail.requested)}. Registra primero la entrada al inventario.`
        : detail?.message ?? fallback,
    );
  }

  setStatus(status: 'scheduled' | 'in_transit'): void {
    this.busy.set(true);
    this.error.set('');
    this.service.changeStatus(this.id, status).subscribe({
      next: (d) => this.done(d),
      error: () => {
        this.busy.set(false);
        this.error.set('No fue posible cambiar el estado.');
      },
    });
  }

  confirmDeliver(): void {
    const name = this.receivedBy().trim();
    if (name.length < 2) return this.formError.set('Escribe el nombre de quien recibe.');
    this.busy.set(true);
    this.service.deliver(this.id, name, this.deliverNotes().trim() || null).subscribe({
      next: (d) => this.done(d),
      error: (e: HttpErrorResponse) => this.failed(e, 'No fue posible registrar la entrega.'),
    });
  }

  confirmCancel(): void {
    const reason = this.cancelReason().trim();
    if (reason.length < 3) return this.formError.set('Escribe el motivo de la cancelación.');
    this.busy.set(true);
    this.service.changeStatus(this.id, 'cancelled', reason).subscribe({
      next: (d) => this.done(d),
      error: (e: HttpErrorResponse) => this.failed(e, 'No fue posible cancelar la entrega.'),
    });
  }

  saveEdit(): void {
    const e = this.edit();
    if (!e.scheduled_date) return this.formError.set('Indica la fecha de entrega.');
    this.busy.set(true);
    this.service
      .update(this.id, {
        scheduled_date: e.scheduled_date,
        owner_user_id: e.owner_user_id || null,
        address: e.address.trim() || null,
        contact_name: e.contact_name.trim() || null,
        contact_phone: e.contact_phone.trim() || null,
        notes: e.notes.trim() || null,
      })
      .subscribe({
        next: (d) => this.done(d),
        error: (err: HttpErrorResponse) => this.failed(err, 'No fue posible guardar los cambios.'),
      });
  }

  uploadEvidence(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    const problem = receiptFileError(file).replace('El comprobante', 'La evidencia');
    if (problem) return this.error.set(problem);
    this.error.set('');
    this.uploading.set(true);
    this.service.uploadEvidence(this.id, file, this.evidenceKind(), this.evidenceNotes().trim() || null).subscribe({
      next: (evidence) => {
        this.uploading.set(false);
        this.evidenceNotes.set('');
        this.delivery.update((d) => (d ? { ...d, evidences: [...d.evidences, evidence] } : d));
      },
      error: (e: HttpErrorResponse) => {
        this.uploading.set(false);
        this.error.set(
          e.status === 413
            ? 'La evidencia no puede pesar más de 10 MB.'
            : e.status === 415 || e.status === 422
              ? 'El archivo no es un PDF o una imagen válida.'
              : e.error?.detail?.message ?? 'No fue posible subir la evidencia.',
        );
      },
    });
  }

  openEvidence(evidence: DeliveryEvidence): void {
    openBlob(this.service.evidence(this.id, evidence.id), evidence.filename, () => this.error.set('No fue posible abrir la evidencia.'));
  }

  removeEvidence(evidence: DeliveryEvidence): void {
    if (!confirm(`¿Quitar la evidencia "${evidence.filename}"?`)) return;
    this.service.deleteEvidence(this.id, evidence.id).subscribe({
      next: () => this.delivery.update((d) => (d ? { ...d, evidences: d.evidences.filter((e) => e.id !== evidence.id) } : d)),
      error: () => this.error.set('No fue posible quitar la evidencia.'),
    });
  }

  downloadPdf(): void {
    const folio = this.delivery()?.folio ?? 'remision';
    openBlob(this.service.pdf(this.id), `${folio}.pdf`, () => this.error.set('No fue posible generar la remisión.'), true);
  }
}
