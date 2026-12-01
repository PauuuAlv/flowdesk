import { ComboOption } from '../../shared/ui/combobox/combobox';

export type SupplierStatus = 'active' | 'inactive';
/** cash = contado, credit = crédito con días, advance = anticipo antes de surtir. */
export type PaymentTerms = 'cash' | 'credit' | 'advance';

export const PAYMENT_TERMS_OPTIONS: ComboOption[] = [
  { value: 'cash', label: 'Contado', hint: 'Se paga al recibir' },
  { value: 'credit', label: 'Crédito', hint: 'Se paga a cierto número de días' },
  { value: 'advance', label: 'Anticipo', hint: 'Se paga antes de surtir' },
];

export function paymentTermsLabel(supplier: Pick<Supplier, 'payment_terms' | 'credit_days'>): string {
  if (supplier.payment_terms === 'credit') return `Crédito a ${supplier.credit_days} días`;
  return supplier.payment_terms === 'advance' ? 'Anticipo' : 'Contado';
}

export interface Supplier {
  id: string;
  company_name: string;
  tax_id: string | null;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  website: string | null;
  address: string | null;
  payment_terms: PaymentTerms;
  credit_days: number;
  lead_time_days: number | null;
  currency: string;
  status: SupplierStatus;
  notes: string | null;
  product_count: number;
  created_at: string;
  updated_at: string;
}

export interface SaveSupplierRequest {
  company_name: string;
  tax_id: string | null;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  website: string | null;
  address: string | null;
  payment_terms: PaymentTerms;
  credit_days: number;
  lead_time_days: number | null;
  currency?: string;
  notes: string | null;
  status?: SupplierStatus;
}

export interface SupplierProduct {
  id: string;
  supplier_id: string;
  supplier_name: string;
  supplier_status: string;
  product_id: string;
  product_name: string;
  product_sku: string;
  product_status: string;
  /** Si la cantidad del producto puede llevar decimales (según su unidad). */
  product_allows_fractions: boolean;
  supplier_sku: string | null;
  cost: number | string;
  currency: string;
  lead_time_days: number | null;
  /** El del producto o, si no tiene, el general del proveedor. */
  effective_lead_time_days: number | null;
  min_order_quantity: number | string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface SaveSupplierProductRequest {
  product_id: string;
  supplier_sku: string | null;
  cost: number;
  currency?: string;
  lead_time_days: number | null;
  min_order_quantity: number | null;
  notes: string | null;
}
