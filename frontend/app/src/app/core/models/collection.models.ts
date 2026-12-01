import { PaymentMethod } from './payment.models';

/** Cobros de clientes y cuentas por cobrar. */

export type CollectionStatus = 'unpaid' | 'partial' | 'paid';
export type ClientPaymentTerms = 'cash' | 'credit' | 'advance';

export const COLLECTION_STATUS_LABELS: Record<CollectionStatus, string> = {
  unpaid: 'Sin cobrar',
  partial: 'Cobro parcial',
  paid: 'Cobrada',
};

export const CLIENT_TERMS_LABELS: Record<ClientPaymentTerms, string> = {
  cash: 'Contado (al entregar)',
  credit: 'Crédito',
  advance: 'Anticipo',
};

export interface ClientPayment {
  id: string;
  quote_id: string;
  quote_folio: string;
  client_id: string;
  client_name: string;
  payment_date: string;
  amount: number | string;
  currency: string;
  method: PaymentMethod;
  reference: string | null;
  notes: string | null;
  status: 'applied' | 'voided';
  void_reason: string | null;
  receipt_filename: string | null;
  receipt_size: number | null;
  created_at: string;
}

export interface QuoteCollection {
  quote_id: string;
  quote_folio: string;
  client_id: string;
  client_name: string;
  owner_name: string;
  issue_date: string;
  currency: string;
  total: number | string;
  collected: number | string;
  balance: number | string;
  status: CollectionStatus;
  payment_terms: ClientPaymentTerms;
  credit_days: number;
  due_date: string | null;
  days_to_due: number | null;
  delivered: boolean;
  payments: ClientPayment[];
}

export interface ReceivablesSummary {
  currency: string;
  pending: number | string;
  overdue: number | string;
  due_next_7_days: number | string;
  collected: number | string;
  sales: number;
}

export interface ReceivablesResponse {
  today: string;
  summary: ReceivablesSummary[];
  sales: QuoteCollection[];
}

/** "Contado (al entregar)", "Crédito a 30 días" o "Anticipo". */
export function termsLabel(terms: ClientPaymentTerms, days: number): string {
  return terms === 'credit' ? `Crédito a ${days} días` : CLIENT_TERMS_LABELS[terms];
}
