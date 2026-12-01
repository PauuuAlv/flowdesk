export type PaymentMethod = 'transfer' | 'cash' | 'check' | 'card' | 'other';
export type PaymentRecordStatus = 'applied' | 'voided';
/** Estado de pago de una orden de compra. */
export type OrderPaymentStatus = 'not_payable' | 'unpaid' | 'partial' | 'paid';

export const PAYMENT_METHOD_LABELS: Record<PaymentMethod, string> = {
  transfer: 'Transferencia',
  cash: 'Efectivo',
  check: 'Cheque',
  card: 'Tarjeta',
  other: 'Otro',
};

export const ORDER_PAYMENT_STATUS_LABELS: Record<OrderPaymentStatus, string> = {
  not_payable: 'Sin cuenta por pagar',
  unpaid: 'Pendiente de pago',
  partial: 'Pago parcial',
  paid: 'Pagada',
};

export interface SupplierPayment {
  id: string;
  purchase_order_id: string;
  purchase_order_folio: string;
  supplier_id: string;
  supplier_name: string;
  payment_date: string;
  amount: number | string;
  currency: string;
  method: PaymentMethod;
  reference: string | null;
  notes: string | null;
  status: PaymentRecordStatus;
  void_reason: string | null;
  receipt_filename: string | null;
  receipt_content_type: string | null;
  receipt_size: number | null;
  created_at: string;
}

/** Comprobantes aceptados: PDF o imagen de hasta 10 MB. */
export const RECEIPT_ACCEPT = 'application/pdf,image/jpeg,image/png,image/webp';
export const RECEIPT_MAX_BYTES = 10 * 1024 * 1024;

/** Mensaje de error si el archivo no sirve como comprobante (vacío si es válido). */
export function receiptFileError(file: File): string {
  if (!RECEIPT_ACCEPT.split(',').includes(file.type)) return 'El comprobante debe ser PDF, JPG, PNG o WebP.';
  if (file.size > RECEIPT_MAX_BYTES) return 'El comprobante no puede pesar más de 10 MB.';
  if (file.size === 0) return 'El archivo está vacío.';
  return '';
}

export function fileSizeLabel(bytes: number | null): string {
  if (!bytes) return '';
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export interface CreatePaymentRequest {
  payment_date: string;
  amount: number;
  method: PaymentMethod;
  reference: string | null;
  notes: string | null;
}

export interface PayableOrder {
  id: string;
  folio: string;
  supplier_id: string;
  supplier_name: string;
  status: string;
  issue_date: string;
  due_date: string;
  days_overdue: number;
  days_to_due: number;
  payment_terms: 'cash' | 'credit' | 'advance';
  credit_days: number;
  currency: string;
  total: number | string;
  paid_amount: number | string;
  balance: number | string;
  payment_status: OrderPaymentStatus;
}

export interface PayablesSummary {
  currency: string;
  pending: number | string;
  overdue: number | string;
  due_next_7_days: number | string;
  orders: number;
}

export interface PayablesResponse {
  today: string;
  summary: PayablesSummary[];
  orders: PayableOrder[];
}

/** "Vence hoy", "Vence en 3 días", "Vencida hace 5 días". */
export function dueLabel(daysToDue: number): string {
  if (daysToDue === 0) return 'Vence hoy';
  if (daysToDue > 0) return daysToDue === 1 ? 'Vence mañana' : `Vence en ${daysToDue} días`;
  const late = -daysToDue;
  return late === 1 ? 'Vencida hace 1 día' : `Vencida hace ${late} días`;
}

/** Fecha local de hoy en formato AAAA-MM-DD (no UTC). */
export function localToday(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}
