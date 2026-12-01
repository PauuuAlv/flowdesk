/** Modelos de inventario, entregas, utilidad/comisiones y reportes. */

// --- Inventario ---------------------------------------------------------------

export type MovementType = 'in' | 'out' | 'adjustment';
export type MovementSource = 'purchase_receipt' | 'delivery' | 'manual' | 'count';

export const MOVEMENT_TYPE_LABELS: Record<MovementType, string> = {
  in: 'Entrada',
  out: 'Salida',
  adjustment: 'Ajuste',
};

export const MOVEMENT_SOURCE_LABELS: Record<MovementSource, string> = {
  purchase_receipt: 'Recepción de compra',
  delivery: 'Entrega a cliente',
  manual: 'Captura manual',
  count: 'Conteo físico',
};

export interface StockItem {
  product_id: string;
  name: string;
  sku: string;
  category: string | null;
  brand: string | null;
  unit: string;
  unit_name: string | null;
  allows_fractions: boolean;
  status: string;
  stock_quantity: number | string;
  min_stock: number | string;
  average_cost: number | string | null;
  cost_currency: string | null;
  stock_value: number | string;
  is_low: boolean;
  last_movement_date: string | null;
}

export interface StockResponse {
  items: StockItem[];
  totals: { currency: string; value: number | string }[];
  low_count: number;
  out_of_stock_count: number;
}

export interface InventoryMovement {
  id: string;
  product_id: string;
  product_name: string;
  product_sku: string;
  movement_type: MovementType;
  source: MovementSource;
  quantity: number | string;
  balance_after: number | string;
  unit_cost: number | string | null;
  currency: string | null;
  movement_date: string;
  purchase_order_id: string | null;
  delivery_id: string | null;
  reference: string | null;
  notes: string | null;
  user_name: string | null;
  created_at: string;
}

export interface CreateMovementRequest {
  product_id: string;
  movement_type: MovementType;
  quantity: number;
  unit_cost: number | null;
  currency: string | null;
  movement_date: string;
  reference: string | null;
  notes: string | null;
}

// --- Entregas -------------------------------------------------------------------

export type DeliveryStatus = 'scheduled' | 'in_transit' | 'delivered' | 'cancelled';
export type EvidenceKind = 'photo' | 'signature' | 'document' | 'other';

export const DELIVERY_STATUS_LABELS: Record<DeliveryStatus, string> = {
  scheduled: 'Programada',
  in_transit: 'En camino',
  delivered: 'Entregada',
  cancelled: 'Cancelada',
};

export const EVIDENCE_KIND_LABELS: Record<EvidenceKind, string> = {
  photo: 'Foto',
  signature: 'Firma de recibido',
  document: 'Documento',
  other: 'Otro',
};

export interface DeliveryItem {
  id: string;
  quote_item_id: string;
  product_id: string | null;
  description: string;
  quantity: number | string;
  tracks_stock: boolean;
  stock_available: number | string | null;
  allows_fractions: boolean;
}

export interface DeliveryEvidence {
  id: string;
  kind: EvidenceKind;
  filename: string;
  content_type: string;
  size: number;
  notes: string | null;
  created_at: string;
}

export interface Delivery {
  id: string;
  folio: string;
  quote_id: string;
  quote_folio: string;
  client_id: string;
  client_name: string;
  owner_user_id: string;
  owner_name: string;
  scheduled_date: string;
  address: string | null;
  contact_name: string | null;
  contact_phone: string | null;
  status: DeliveryStatus;
  delivered_at: string | null;
  received_by: string | null;
  notes: string | null;
  cancel_reason: string | null;
  items: DeliveryItem[];
  evidences: DeliveryEvidence[];
  created_at: string;
}

export interface DeliverySummary {
  id: string;
  folio: string;
  quote_id: string;
  quote_folio: string;
  client_id: string;
  client_name: string;
  owner_name: string;
  scheduled_date: string;
  status: DeliveryStatus;
  delivered_at: string | null;
  received_by: string | null;
  items_count: number;
  evidences_count: number;
}

export interface PendingQuoteItem {
  quote_item_id: string;
  product_id: string | null;
  description: string;
  quantity: number | string;
  delivered: number | string;
  scheduled: number | string;
  pending: number | string;
  tracks_stock: boolean;
  stock_available: number | string | null;
  allows_fractions: boolean;
}

export interface PendingQuote {
  quote_id: string;
  quote_folio: string;
  client_id: string;
  client_name: string;
  client_contact: string | null;
  client_phone: string | null;
  owner_user_id: string;
  owner_name: string;
  issue_date: string;
  items: PendingQuoteItem[];
  fully_scheduled: boolean;
  fully_delivered: boolean;
}

export interface DeliveryHeaderRequest {
  scheduled_date: string;
  owner_user_id: string | null;
  address: string | null;
  contact_name: string | null;
  contact_phone: string | null;
  notes: string | null;
}

export interface CreateDeliveryRequest extends DeliveryHeaderRequest {
  quote_id: string;
  items: { quote_item_id: string; quantity: number }[];
}

// --- Utilidad y comisiones ------------------------------------------------------------

export type ExpenseCategory = 'freight' | 'installation' | 'travel' | 'fees' | 'other';
export type CommissionBasis = 'profit' | 'sales';
export type CommissionStatus = 'paid' | 'pending' | 'awaiting_collection' | 'none';

export const EXPENSE_CATEGORY_LABELS: Record<ExpenseCategory, string> = {
  freight: 'Flete',
  installation: 'Instalación',
  travel: 'Viáticos',
  fees: 'Honorarios',
  other: 'Otro',
};

export const COMMISSION_STATUS_LABELS: Record<CommissionStatus, string> = {
  paid: 'Liquidada',
  pending: 'Lista para liquidar',
  awaiting_collection: 'Esperando cobro',
  none: 'Sin comisión',
};

export const COST_SOURCE_LABELS: Partial<Record<string, string>> = {
  purchase_order: 'Orden de compra',
  inventory: 'Costo promedio del inventario',
  estimate: 'Estimado con el costo del proveedor',
  manual: 'Costo capturado en la revisión',
  mixed: 'Orden de compra + inventario',
  missing: 'Sin costo registrado',
  extra: 'Concepto adicional de la orden',
};

export interface OperationSummary {
  quote_id: string;
  quote_folio: string;
  client_id: string;
  client_name: string;
  owner_user_id: string;
  owner_name: string;
  issue_date: string;
  currency: string;
  revenue: number | string;
  purchase_cost: number | string;
  expenses: number | string;
  profit: number | string;
  margin: number | string | null;
  has_missing_cost: boolean;
  /** Tiene partidas sin costo y nadie ha confirmado que su utilidad sea la correcta. */
  needs_cost_review: boolean;
  profit_confirmed: boolean;
  /** Venta de lo que no tiene costo: lo que podría estar inflando la utilidad. */
  missing_sale_amount: number | string;
  commission_rate: number | string;
  commission_basis: CommissionBasis;
  commission_amount: number | string;
  commission_status: CommissionStatus;
  total_with_tax: number | string;
  collected: number | string;
  collected_net: number | string;
  balance: number | string;
  collection_status: 'unpaid' | 'partial' | 'paid';
  realized_profit: number | string;
}

export interface CostLine {
  quote_item_id: string | null;
  description: string;
  quantity: number | string;
  sale_amount: number | string;
  cost_amount: number | string;
  profit: number | string;
  source: string;
  missing_quantity: number | string;
  /** Costo unitario capturado al revisar la utilidad. */
  cost_override: number | string | null;
}

export interface OperationExpense {
  id: string;
  expense_date: string;
  category: ExpenseCategory;
  description: string;
  amount: number | string;
  currency: string;
  reference: string | null;
  notes: string | null;
  created_at: string;
}

export interface CommissionPayment {
  id: string;
  quote_id: string;
  quote_folio: string;
  client_name: string;
  user_id: string;
  user_name: string;
  basis: CommissionBasis;
  base_amount: number | string;
  rate: number | string;
  amount: number | string;
  currency: string;
  paid_date: string;
  reference: string | null;
  notes: string | null;
  status: 'applied' | 'voided';
  void_reason: string | null;
  created_at: string;
}

export interface OperationDetail extends OperationSummary {
  commission_base: number | string;
  lines: CostLine[];
  orders: { id: string; folio: string; supplier_name: string; status: string; currency: string; subtotal: number | string; total: number | string }[];
  expense_items: OperationExpense[];
  commission_payment: CommissionPayment | null;
  warnings: string[];
  profit_confirmed_at: string | null;
  profit_confirmed_by_name: string | null;
}

export interface CurrencyTotals {
  currency: string;
  revenue: number | string;
  purchase_cost: number | string;
  expenses: number | string;
  profit: number | string;
  margin: number | string | null;
  commission_pending: number | string;
  commission_paid: number | string;
  commission_awaiting: number | string;
  collected: number | string;
  collected_net: number | string;
  receivable: number | string;
  realized_profit: number | string;
  operations: number;
  pending_review: number;
  excluded: number;
}

/** Operaciones con partidas sin costo sin confirmar: se suman con aviso o no se suman. */
export type MissingCostPolicy = 'warn' | 'exclude';

export interface OperationsResponse {
  missing_cost_policy: MissingCostPolicy;
  totals: CurrencyTotals[];
  operations: OperationSummary[];
}

export interface SellerRate {
  user_id: string;
  name: string;
  email: string;
  role: string | null;
  commission_rate: number | string | null;
}

export interface CommissionSettings {
  commission_rate: number | string;
  commission_basis: CommissionBasis;
  missing_cost_policy: MissingCostPolicy;
  users: SellerRate[];
}

// --- Reportes ---------------------------------------------------------------------------

export interface ReportRow {
  key: string;
  label: string;
  currency: string | null;
  values: Record<string, number | string | null>;
}

export interface Report {
  date_from: string;
  date_to: string;
  totals: ReportRow[];
  groups: Record<string, ReportRow[]>;
  rows: Record<string, string>[];
  notices?: string[];
  /** Operaciones cuya utilidad hay que revisar (partidas sin costo sin confirmar). */
  review?: {
    quote_id: string;
    folio: string;
    client: string;
    seller: string;
    currency: string;
    profit: string;
    missing_sale: string;
    excluded: boolean;
  }[];
}

/** "1,234.5" sin ceros sobrantes: para cantidades (no dinero). */
export function formatQuantity(value: number | string | null | undefined): string {
  const number = Number(value ?? 0);
  return new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 }).format(number);
}

/** Descarga filas como CSV (UTF-8 con BOM para que Excel respete acentos). */
export function downloadCsv(filename: string, rows: Record<string, unknown>[]): void {
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const escape = (value: unknown) => {
    const text = String(value ?? '');
    // Evita que Excel interprete una celda como fórmula.
    const safe = /^[=+\-@]/.test(text) && Number.isNaN(Number(text)) ? `'${text}` : text;
    return /[",\n;]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
  };
  const csv = [headers.join(','), ...rows.map((row) => headers.map((h) => escape(row[h])).join(','))].join('\r\n');
  const url = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
