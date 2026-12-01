import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import {
  CommissionPayment,
  CommissionSettings,
  CreateDeliveryRequest,
  CreateMovementRequest,
  Delivery,
  DeliveryEvidence,
  DeliveryHeaderRequest,
  DeliveryStatus,
  DeliverySummary,
  EvidenceKind,
  InventoryMovement,
  OperationDetail,
  OperationsResponse,
  PendingQuote,
  Report,
  StockItem,
  StockResponse,
} from '../models/operations.models';

function params(values: Record<string, string | null | undefined>): Record<string, string> {
  return Object.fromEntries(Object.entries(values).filter(([, v]) => v)) as Record<string, string>;
}

/** Abre un archivo protegido en otra pestaña (o lo descarga si se bloquea). */
export function openBlob(request: Observable<Blob>, filename: string, onError: () => void, download = false): void {
  const tab = download ? null : window.open('', '_blank');
  request.subscribe({
    next: (blob) => {
      const url = URL.createObjectURL(blob);
      if (tab && !tab.closed) {
        tab.location.href = url;
      } else {
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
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

@Injectable({ providedIn: 'root' })
export class InventoryService {
  private readonly http = inject(HttpClient);

  stock(): Observable<StockResponse> {
    return this.http.get<StockResponse>('/api/inventory');
  }

  movements(filters: { productId?: string; type?: string; source?: string; from?: string; to?: string } = {}): Observable<InventoryMovement[]> {
    return this.http.get<InventoryMovement[]>('/api/inventory/movements', {
      params: params({
        product_id: filters.productId,
        movement_type: filters.type,
        source: filters.source,
        date_from: filters.from,
        date_to: filters.to,
      }),
    });
  }

  createMovement(body: CreateMovementRequest): Observable<InventoryMovement> {
    return this.http.post<InventoryMovement>('/api/inventory/movements', body);
  }

  setMinStock(productId: string, minStock: number): Observable<StockItem> {
    return this.http.patch<StockItem>(`/api/inventory/products/${productId}`, { min_stock: minStock });
  }
}

@Injectable({ providedIn: 'root' })
export class DeliveryService {
  private readonly http = inject(HttpClient);

  list(filters: { status?: string; quoteId?: string } = {}): Observable<DeliverySummary[]> {
    return this.http.get<DeliverySummary[]>('/api/deliveries', {
      params: params({ status: filters.status, quote_id: filters.quoteId }),
    });
  }

  assignees(): Observable<{ id: string; name: string }[]> {
    return this.http.get<{ id: string; name: string }[]>('/api/deliveries/assignees');
  }

  pendingQuotes(): Observable<PendingQuote[]> {
    return this.http.get<PendingQuote[]>('/api/deliveries/pending-quotes');
  }

  quoteStatus(quoteId: string): Observable<PendingQuote> {
    return this.http.get<PendingQuote>(`/api/deliveries/quote/${quoteId}`);
  }

  get(id: string): Observable<Delivery> {
    return this.http.get<Delivery>(`/api/deliveries/${id}`);
  }

  create(body: CreateDeliveryRequest): Observable<Delivery> {
    return this.http.post<Delivery>('/api/deliveries', body);
  }

  update(id: string, body: DeliveryHeaderRequest): Observable<Delivery> {
    return this.http.patch<Delivery>(`/api/deliveries/${id}`, body);
  }

  changeStatus(id: string, status: Exclude<DeliveryStatus, 'delivered'>, reason: string | null = null): Observable<Delivery> {
    return this.http.post<Delivery>(`/api/deliveries/${id}/status`, { status, reason });
  }

  deliver(id: string, receivedBy: string, notes: string | null): Observable<Delivery> {
    return this.http.post<Delivery>(`/api/deliveries/${id}/deliver`, { received_by: receivedBy, notes });
  }

  uploadEvidence(id: string, file: File, kind: EvidenceKind, notes: string | null): Observable<DeliveryEvidence> {
    const body = new FormData();
    body.append('file', file, file.name);
    body.append('kind', kind);
    if (notes) body.append('notes', notes);
    return this.http.post<DeliveryEvidence>(`/api/deliveries/${id}/evidences`, body);
  }

  evidence(id: string, evidenceId: string): Observable<Blob> {
    return this.http.get(`/api/deliveries/${id}/evidences/${evidenceId}`, { responseType: 'blob' });
  }

  deleteEvidence(id: string, evidenceId: string): Observable<void> {
    return this.http.delete<void>(`/api/deliveries/${id}/evidences/${evidenceId}`);
  }

  pdf(id: string): Observable<Blob> {
    return this.http.get(`/api/deliveries/${id}/pdf`, { responseType: 'blob' });
  }
}

@Injectable({ providedIn: 'root' })
export class ProfitabilityService {
  private readonly http = inject(HttpClient);

  list(filters: { from?: string; to?: string; ownerId?: string } = {}): Observable<OperationsResponse> {
    return this.http.get<OperationsResponse>('/api/profitability', {
      params: params({ date_from: filters.from, date_to: filters.to, owner_user_id: filters.ownerId }),
    });
  }

  get(quoteId: string): Observable<OperationDetail> {
    return this.http.get<OperationDetail>(`/api/profitability/${quoteId}`);
  }

  addExpense(quoteId: string, body: Record<string, unknown>): Observable<OperationDetail> {
    return this.http.post<OperationDetail>(`/api/profitability/${quoteId}/expenses`, body);
  }

  deleteExpense(quoteId: string, expenseId: string): Observable<void> {
    return this.http.delete<void>(`/api/profitability/${quoteId}/expenses/${expenseId}`);
  }

  payCommission(quoteId: string, body: { paid_date: string; reference: string | null; notes: string | null }): Observable<OperationDetail> {
    return this.http.post<OperationDetail>(`/api/profitability/${quoteId}/commission`, body);
  }

  voidCommission(quoteId: string, paymentId: string, reason: string): Observable<OperationDetail> {
    return this.http.post<OperationDetail>(`/api/profitability/${quoteId}/commission/${paymentId}/void`, { reason });
  }

  /** Captura costos de partidas sin costo y/o confirma (o des-confirma) la utilidad. */
  reviewCosts(
    quoteId: string,
    body: { costs: { quote_item_id: string; unit_cost: number | null }[]; confirmed: boolean | null },
  ): Observable<OperationDetail> {
    return this.http.post<OperationDetail>(`/api/profitability/${quoteId}/cost-review`, body);
  }

  commissionPayments(): Observable<CommissionPayment[]> {
    return this.http.get<CommissionPayment[]>('/api/profitability/commissions');
  }

  settings(): Observable<CommissionSettings> {
    return this.http.get<CommissionSettings>('/api/profitability/settings');
  }

  saveSettings(body: {
    commission_rate: number;
    commission_basis: string;
    missing_cost_policy?: string;
    users: { user_id: string; commission_rate: number | null }[];
  }): Observable<CommissionSettings> {
    return this.http.put<CommissionSettings>('/api/profitability/settings', body);
  }
}

export type ReportKind = 'sales' | 'collections' | 'purchases' | 'inventory' | 'profit' | 'commissions';

@Injectable({ providedIn: 'root' })
export class ReportService {
  private readonly http = inject(HttpClient);

  get(kind: ReportKind, from: string, to: string): Observable<Report> {
    return this.http.get<Report>(`/api/reports/${kind}`, { params: params({ date_from: from, date_to: to }) });
  }

  pdf(kind: ReportKind, from: string, to: string): Observable<Blob> {
    return this.http.get(`/api/reports/${kind}/pdf`, { params: params({ date_from: from, date_to: to }), responseType: 'blob' });
  }
}
