import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import {
  GenerateFromQuoteResult,
  PurchaseOrder,
  SavePurchaseOrderRequest,
} from '../models/purchase-order.models';

@Injectable({ providedIn: 'root' })
export class PurchaseOrderService {
  private readonly http = inject(HttpClient);

  list(filters: { quoteId?: string; supplierId?: string } = {}): Observable<PurchaseOrder[]> {
    const params: Record<string, string> = {};
    if (filters.quoteId) params['quote_id'] = filters.quoteId;
    if (filters.supplierId) params['supplier_id'] = filters.supplierId;
    return this.http.get<PurchaseOrder[]>('/api/purchase-orders', { params });
  }

  get(id: string): Observable<PurchaseOrder> {
    return this.http.get<PurchaseOrder>(`/api/purchase-orders/${id}`);
  }

  save(body: SavePurchaseOrderRequest, id?: string): Observable<PurchaseOrder> {
    return id
      ? this.http.patch<PurchaseOrder>(`/api/purchase-orders/${id}`, body)
      : this.http.post<PurchaseOrder>('/api/purchase-orders', body);
  }

  status(id: string, status: 'sent' | 'cancelled'): Observable<PurchaseOrder> {
    return this.http.patch<PurchaseOrder>(`/api/purchase-orders/${id}/status`, { status });
  }

  receive(id: string, items: { item_id: string; quantity: number }[]): Observable<PurchaseOrder> {
    return this.http.post<PurchaseOrder>(`/api/purchase-orders/${id}/receive`, { items });
  }

  /** Envía la orden por correo al proveedor (un borrador pasa a "enviada"). */
  send(id: string, message: string | null): Observable<PurchaseOrder> {
    return this.http.post<PurchaseOrder>(`/api/purchase-orders/${id}/send`, { message });
  }

  generateFromQuote(quoteId: string): Observable<GenerateFromQuoteResult> {
    // Zona horaria del navegador: la fecha de emisión es "hoy" del usuario, no del servidor.
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return this.http.post<GenerateFromQuoteResult>(`/api/purchase-orders/from-quote/${quoteId}`, {}, { params: { tz } });
  }

  pdf(id: string): Observable<Blob> {
    return this.http.get(`/api/purchase-orders/${id}/pdf`, { responseType: 'blob' });
  }
}
