import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { CreatePaymentRequest, PayablesResponse, SupplierPayment } from '../models/payment.models';

function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

@Injectable({ providedIn: 'root' })
export class SupplierPaymentService {
  private readonly http = inject(HttpClient);

  forOrder(orderId: string): Observable<SupplierPayment[]> {
    return this.http.get<SupplierPayment[]>(`/api/purchase-orders/${orderId}/payments`);
  }

  create(orderId: string, body: CreatePaymentRequest): Observable<SupplierPayment> {
    return this.http.post<SupplierPayment>(`/api/purchase-orders/${orderId}/payments`, body);
  }

  void(orderId: string, paymentId: string, reason: string): Observable<SupplierPayment> {
    return this.http.post<SupplierPayment>(`/api/purchase-orders/${orderId}/payments/${paymentId}/void`, { reason });
  }

  uploadReceipt(orderId: string, paymentId: string, file: File): Observable<SupplierPayment> {
    const body = new FormData();
    body.append('receipt', file, file.name);
    return this.http.post<SupplierPayment>(`/api/purchase-orders/${orderId}/payments/${paymentId}/receipt`, body);
  }

  receipt(orderId: string, paymentId: string): Observable<Blob> {
    return this.http.get(`/api/purchase-orders/${orderId}/payments/${paymentId}/receipt`, { responseType: 'blob' });
  }

  deleteReceipt(orderId: string, paymentId: string): Observable<void> {
    return this.http.delete<void>(`/api/purchase-orders/${orderId}/payments/${paymentId}/receipt`);
  }

  /**
   * Abre el comprobante en otra pestaña. La pestaña se abre antes de descargar
   * (en el mismo clic) para que el navegador no la bloquee; si aun así se
   * bloquea, el archivo se descarga.
   */
  openReceipt(payment: SupplierPayment, onError: () => void): void {
    const tab = window.open('', '_blank');
    this.receipt(payment.purchase_order_id, payment.id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        if (tab && !tab.closed) {
          tab.location.href = url;
        } else {
          const link = document.createElement('a');
          link.href = url;
          link.download = payment.receipt_filename || 'comprobante';
          link.click();
        }
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      },
      error: () => {
        tab?.close();
        onError();
      },
    });
  }

  /** Órdenes con saldo y totales por moneda ("hoy" según la zona del navegador). */
  payables(supplierId?: string): Observable<PayablesResponse> {
    const params: Record<string, string> = { tz: browserTimeZone() };
    if (supplierId) params['supplier_id'] = supplierId;
    return this.http.get<PayablesResponse>('/api/payables', { params });
  }

  history(filters: { supplierId?: string; from?: string; to?: string } = {}): Observable<SupplierPayment[]> {
    const params: Record<string, string> = {};
    if (filters.supplierId) params['supplier_id'] = filters.supplierId;
    if (filters.from) params['date_from'] = filters.from;
    if (filters.to) params['date_to'] = filters.to;
    return this.http.get<SupplierPayment[]>('/api/payables/payments', { params });
  }
}
