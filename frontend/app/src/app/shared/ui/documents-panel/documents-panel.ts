import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, input, OnInit, signal } from '@angular/core';

import { CrmDocument, DOCUMENT_ACCEPT, DocumentEntity } from '../../../core/models/crm-service.models';
import { fileSizeLabel } from '../../../core/models/payment.models';
import { PERMISSIONS } from '../../../core/models/permission.models';
import { DocumentService } from '../../../core/services/crm-service.service';
import { openBlob } from '../../../core/services/operations.service';
import { SessionService } from '../../../core/services/session.service';

const MAX_BYTES = 10 * 1024 * 1024;

/** Documentos adjuntos de un registro (cliente, lead, oportunidad, contrato o ticket). */
@Component({
  selector: 'app-documents-panel',
  templateUrl: './documents-panel.html',
  styleUrls: ['../module-page.scss', '../module-data.scss', './documents-panel.scss'],
})
export class DocumentsPanel implements OnInit {
  private readonly service = inject(DocumentService);
  private readonly permissions = inject(SessionService).getUser()?.permissions ?? [];

  readonly entityType = input.required<DocumentEntity>();
  readonly entityId = input.required<string>();
  readonly title = input('Documentos');

  readonly canView = this.permissions.includes(PERMISSIONS.documentsView);
  readonly canUpload = this.permissions.includes(PERMISSIONS.documentsUpload);
  readonly canDelete = this.permissions.includes(PERMISSIONS.documentsDelete);
  readonly accept = DOCUMENT_ACCEPT;
  readonly size = fileSizeLabel;

  readonly documents = signal<CrmDocument[]>([]);
  readonly loading = signal(true);
  readonly uploading = signal(false);
  readonly error = signal('');
  readonly description = signal('');

  ngOnInit(): void {
    if (!this.canView) return;
    this.service.list(this.entityType(), this.entityId()).subscribe({
      next: (docs) => {
        this.documents.set(docs);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar los documentos.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  date(value: string): string {
    return new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium' }).format(new Date(value));
  }

  upload(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    if (file.size > MAX_BYTES) return this.error.set('El archivo no puede pesar más de 10 MB.');
    if (file.type && !this.accept.split(',').includes(file.type)) {
      return this.error.set('Formato no permitido. Usa PDF, imagen, Word, Excel, PowerPoint, TXT o CSV.');
    }
    this.error.set('');
    this.uploading.set(true);
    this.service.upload(this.entityType(), this.entityId(), file, this.description().trim() || null).subscribe({
      next: (doc) => {
        this.uploading.set(false);
        this.description.set('');
        this.documents.update((docs) => [doc, ...docs]);
      },
      error: (e: HttpErrorResponse) => {
        this.uploading.set(false);
        this.error.set(
          e.status === 413
            ? 'El archivo no puede pesar más de 10 MB.'
            : e.status === 415 || e.status === 422
              ? 'El archivo no es válido o su formato no está permitido.'
              : e.error?.detail?.message ?? 'No fue posible subir el documento.',
        );
      },
    });
  }

  open(doc: CrmDocument): void {
    openBlob(this.service.file(doc.id), doc.filename, () => this.error.set('No fue posible abrir el documento.'));
  }

  remove(doc: CrmDocument): void {
    if (!confirm(`¿Eliminar el documento "${doc.filename}"? No se puede deshacer.`)) return;
    this.service.delete(doc.id).subscribe({
      next: () => this.documents.update((docs) => docs.filter((d) => d.id !== doc.id)),
      error: () => this.error.set('No fue posible eliminar el documento.'),
    });
  }
}
