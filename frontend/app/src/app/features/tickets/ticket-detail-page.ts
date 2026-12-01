import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

import {
  TICKET_CATEGORY_LABELS,
  TICKET_PRIORITY_LABELS,
  TICKET_STATUS_LABELS,
  TicketComment,
  TicketDetail,
  TicketStatus,
} from '../../core/models/crm-service.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { TicketService } from '../../core/services/crm-service.service';
import { SessionService } from '../../core/services/session.service';
import { DocumentsPanel } from '../../shared/ui/documents-panel/documents-panel';

/** Detalle del ticket con su seguimiento (comentarios y cambios de estado). */
@Component({
  selector: 'app-ticket-detail-page',
  imports: [RouterLink, DocumentsPanel],
  templateUrl: './ticket-detail-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './tickets.scss'],
})
export class TicketDetailPage {
  private readonly service = inject(TicketService);
  private readonly id = inject(ActivatedRoute).snapshot.paramMap.get('ticketId') ?? '';
  readonly canUpdate = Boolean(inject(SessionService).getUser()?.permissions?.includes(PERMISSIONS.ticketsUpdate));
  readonly statusLabels = TICKET_STATUS_LABELS;
  readonly priorityLabels = TICKET_PRIORITY_LABELS;
  readonly categoryLabels = TICKET_CATEGORY_LABELS;
  readonly statuses = Object.entries(TICKET_STATUS_LABELS) as [TicketStatus, string][];

  readonly ticket = signal<TicketDetail | null>(null);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly body = signal('');
  readonly internal = signal(false);
  readonly nextStatus = signal<TicketStatus | ''>('');
  readonly busy = signal(false);

  constructor() {
    this.service.get(this.id).subscribe({
      next: (t) => {
        this.ticket.set(t);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible cargar el ticket.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  when(value: string): string {
    return new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
  }

  statusChange(comment: TicketComment): string {
    if (!comment.status_change || comment.status_change === 'assignment') return '';
    const [, to] = comment.status_change.split('->');
    return `Cambió el estado a «${TICKET_STATUS_LABELS[to as TicketStatus] ?? to}»`;
  }

  /** Atajo: marca el estado y deja el foco en el comentario. */
  quickStatus(status: TicketStatus): void {
    this.nextStatus.set(status);
    if (!this.body().trim()) {
      this.body.set(status === 'resolved' ? 'Se resolvió la solicitud.' : status === 'closed' ? 'Se cierra el ticket.' : 'Se atiende el ticket.');
    }
  }

  send(): void {
    const body = this.body().trim();
    if (!body) return this.error.set('Escribe el comentario de seguimiento.');
    this.busy.set(true);
    this.error.set('');
    this.service.comment(this.id, body, this.internal(), this.nextStatus() || null).subscribe({
      next: (t) => {
        this.busy.set(false);
        this.ticket.set(t);
        this.body.set('');
        this.internal.set(false);
        this.nextStatus.set('');
      },
      error: (e: HttpErrorResponse) => {
        this.busy.set(false);
        this.error.set(e.error?.detail?.message ?? 'No fue posible guardar el comentario.');
      },
    });
  }
}
