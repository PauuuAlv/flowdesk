import { ComboOption } from '../../shared/ui/combobox/combobox';
import { OrderPaymentStatus } from './payment.models';
import { paymentTermsLabel } from './supplier.models';

export type PurchaseOrderStatus = 'draft' | 'sent' | 'partial' | 'received' | 'cancelled';

export const PURCHASE_ORDER_STATUS_LABELS: Record<PurchaseOrderStatus, string> = {
  draft: 'Borrador',
  sent: 'Enviada',
  partial: 'Recibida parcial',
  received: 'Recibida',
  cancelled: 'Cancelada',
};

export const PURCHASE_ORDER_STATUS_OPTIONS: ComboOption[] = [
  { value: 'draft', label: 'Borradores' },
  { value: 'sent', label: 'Enviadas' },
  { value: 'partial', label: 'Recibidas parcialmente' },
  { value: 'received', label: 'Recibidas' },
  { value: 'cancelled', label: 'Canceladas' },
];

export interface PurchaseOrderItem {
  id: string;
  product_id: string | null;
  product_sku: string | null;
  quote_item_id: string | null;
  position: number;
  description: string;
  supplier_sku: string | null;
  quantity: number | string;
  unit_cost: number | string;
  tax_rate: number | string;
  amount: number | string;
  received_quantity: number | string;
  /** Si la cantidad puede llevar decimales (según la unidad del producto). */
  allows_fractions: boolean;
  pending_quantity: number | string;
}

export interface PurchaseOrder {
  id: string;
  folio: string;
  supplier_id: string;
  supplier_name: string;
  supplier_email: string | null;
  supplier_contact: string | null;
  quote_id: string | null;
  quote_folio: string | null;
  client_name: string | null;
  owner_user_id: string;
  owner_name: string;
  issue_date: string;
  expected_date: string | null;
  currency: string;
  payment_terms: 'cash' | 'credit' | 'advance';
  credit_days: number;
  subtotal: number | string;
  tax: number | string;
  total: number | string;
  status: PurchaseOrderStatus;
  notes: string | null;
  items: PurchaseOrderItem[];
  /** Cuentas por pagar. */
  due_date: string;
  paid_amount: number | string;
  balance: number | string;
  payment_status: OrderPaymentStatus;
  days_overdue: number;
  created_at: string;
  updated_at: string;
}

export interface SavePurchaseOrderItem {
  product_id: string | null;
  quote_item_id: string | null;
  description: string;
  supplier_sku: string | null;
  quantity: number;
  unit_cost: number;
  tax_rate: number;
}

export interface SavePurchaseOrderRequest {
  supplier_id: string;
  quote_id: string | null;
  issue_date: string;
  expected_date: string | null;
  currency?: string;
  notes: string | null;
  items: SavePurchaseOrderItem[];
}

export interface GenerateFromQuoteResult {
  orders: PurchaseOrder[];
  unassigned: string[];
}

export function purchaseOrderPaymentLabel(order: PurchaseOrder): string {
  return paymentTermsLabel(order);
}
