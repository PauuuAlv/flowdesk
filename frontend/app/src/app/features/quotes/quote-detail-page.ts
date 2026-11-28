import { Component, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Quote, QuoteStatus } from '../../core/models/quote.models';
import { QuoteService } from '../../core/services/quote.service';
import { formatMoney } from '../../core/models/currency.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { SessionService } from '../../core/services/session.service';
import { QuotePurchaseOrders } from './quote-purchase-orders';
@Component({
  selector: 'app-quote-detail-page',
  imports: [RouterLink, QuotePurchaseOrders],
  templateUrl: './quote-detail-page.html',
  // Botones, avisos y diálogo de envío con el mismo diseño que el detalle de orden de compra.
  styleUrls: ['./quote-detail-page.scss', '../purchase-orders/purchase-order-detail-page.scss'],
})
export class QuoteDetailPage {
  private s = inject(QuoteService);
  private id = inject(ActivatedRoute).snapshot.paramMap.get('quoteId')!;
  quote = signal<Quote | null>(null);
  error = signal('');
  downloading = signal(false);
  notice = signal('');
  /** Envío por correo de un borrador (mismo envío que en la lista de cotizaciones). */
  canSend = Boolean(inject(SessionService).getUser()?.permissions?.includes(PERMISSIONS.quotesStatus));
  sending = signal(false);
  sendBusy = signal(false);
  sendMessage = signal('');
  sendError = signal('');
  openSend() {
    this.sendMessage.set('');
    this.sendError.set('');
    this.sending.set(true);
  }
  closeSend() {
    if (!this.sendBusy()) this.sending.set(false);
  }
  confirmSend() {
    if (this.sendBusy()) return;
    this.sendBusy.set(true);
    this.sendError.set('');
    this.s.send(this.id, this.sendMessage().trim() || null).subscribe({
      next: (quote) => {
        this.quote.set(quote);
        this.sendBusy.set(false);
        this.sending.set(false);
        this.notice.set(`Cotización ${quote.folio} enviada a ${quote.client_email}; quedó como enviada.`);
      },
      error: (err) => {
        this.sendBusy.set(false);
        this.sendError.set(
          err?.status === 422
            ? 'El cliente no tiene un correo registrado.'
            : 'No fue posible enviar el correo. Revisa la configuración de correo e inténtalo de nuevo.',
        );
      },
    });
  }
  /** Las órdenes de compra de una cotización aceptada (si puede verlas). */
  canViewPurchaseOrders = Boolean(
    inject(SessionService).getUser()?.permissions?.includes(PERMISSIONS.purchaseOrdersView),
  );
  constructor() {
    this.s
      .get(this.id)
      .subscribe({
        next: (x) => this.quote.set(x),
        error: () => this.error.set('No fue posible cargar la cotización.'),
      });
  }
  money(x: number, currency: string) {
    return formatMoney(x, currency);
  }
  label(x: QuoteStatus) {
    return {
      draft: 'Borrador',
      sent: 'Enviada',
      accepted: 'Aceptada',
      rejected: 'Rechazada',
      expired: 'Vencida',
    }[x];
  }
  download() {
    this.downloading.set(true);
    this.s.pdf(this.id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${this.quote()?.folio ?? 'cotizacion'}.pdf`;
        a.click();
        URL.revokeObjectURL(url);
        this.downloading.set(false);
      },
      error: () => {
        this.error.set('No fue posible generar el PDF.');
        this.downloading.set(false);
      },
    });
  }
}
