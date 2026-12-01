import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { ClientPayment, QuoteCollection, ReceivablesResponse } from '../models/collection.models';
import { CreatePaymentRequest } from '../models/payment.models';

@Injectable({ providedIn: 'root' })
export class CollectionService {
  private readonly http = inject(HttpClient);

  forQuote(quoteId: string): Observable<QuoteCollection> {
    return this.http.get<QuoteCollection>(`/api/quotes/${quoteId}/collections`);
  }

  create(quoteId: string, body: CreatePaymentRequest): Observable<QuoteCollection> {
    return this.http.post<QuoteCollection>(`/api/quotes/${quoteId}/collections`, body);
  }

  void(quoteId: string, paymentId: string, reason: string): Observable<QuoteCollection> {
    return this.http.post<QuoteCollection>(`/api/quotes/${quoteId}/collections/${paymentId}/void`, { reason });
  }

  uploadReceipt(quoteId: string, paymentId: string, file: File): Observable<QuoteCollection> {
    const body = new FormData();
    body.append('receipt', file, file.name);
    return this.http.post<QuoteCollection>(`/api/quotes/${quoteId}/collections/${paymentId}/receipt`, body);
  }

  receipt(quoteId: string, paymentId: string): Observable<Blob> {
    return this.http.get(`/api/quotes/${quoteId}/collections/${paymentId}/receipt`, { responseType: 'blob' });
  }

  receivables(): Observable<ReceivablesResponse> {
    return this.http.get<ReceivablesResponse>('/api/receivables', {
      params: { tz: Intl.DateTimeFormat().resolvedOptions().timeZone },
    });
  }

  history(): Observable<ClientPayment[]> {
    return this.http.get<ClientPayment[]>('/api/receivables/payments');
  }
}
