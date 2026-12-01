/** Leads, contratos, renovaciones, tickets y documentos. */

/** Se deriva de la etapa del pipeline de prospectos: abierta, ganada (cliente) o perdida. */
export type LeadStatus = 'open' | 'discarded' | 'converted';
export type LeadSource = 'web' | 'referral' | 'phone' | 'event' | 'social' | 'other';

export const LEAD_STATUS_LABELS: Record<LeadStatus, string> = {
  open: 'En seguimiento',
  discarded: 'Descartado',
  converted: 'Convertido en cliente',
};

/** Etapa del pipeline de prospectos (columna del tablero). */
export interface LeadStage {
  id: string;
  key: string;
  name: string;
  stage_type: 'normal' | 'won' | 'lost';
  position: number;
  color: string;
}

/** Pipeline de prospectos de la empresa (se crea de cajón, como el de Ventas). */
export interface LeadPipeline {
  id: string;
  name: string;
  description: string | null;
  color: string;
  stages: LeadStage[];
}

export const LEAD_SOURCE_LABELS: Record<LeadSource, string> = {
  web: 'Sitio web',
  referral: 'Recomendación',
  phone: 'Llamada',
  event: 'Evento',
  social: 'Redes sociales',
  other: 'Otro',
};

export interface Lead {
  id: string;
  full_name: string;
  company_name: string | null;
  email: string | null;
  phone: string | null;
  job_title: string | null;
  source: LeadSource;
  status: LeadStatus;
  /** Etapa en el pipeline de prospectos. */
  stage_id: string | null;
  stage_name: string | null;
  stage_color: string | null;
  stage_type: 'normal' | 'won' | 'lost' | null;
  owner_user_id: string;
  owner_name: string;
  estimated_amount: number | string | null;
  currency: string;
  notes: string | null;
  discard_reason: string | null;
  converted_at: string | null;
  converted_client_id: string | null;
  converted_opportunity_id: string | null;
  /** Seguimiento en el pipeline de prospectos. */
  pending_activities: number;
  next_activity_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SaveLeadRequest {
  full_name: string;
  company_name: string | null;
  email: string | null;
  phone: string | null;
  job_title: string | null;
  source: LeadSource;
  owner_user_id: string | null;
  estimated_amount: number | null;
  currency: string | null;
  notes: string | null;
}

export interface ConvertLeadRequest {
  client_id: string | null;
  company_name: string | null;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  tax_id: string | null;
  create_opportunity: boolean;
  opportunity_name: string | null;
  amount: number | null;
  currency: string | null;
  expected_close_date: string | null;
}

export type ContractStatus = 'active' | 'cancelled' | 'renewed';
export type ContractEffectiveStatus = 'active' | 'expiring' | 'expired' | 'cancelled' | 'renewed';
export type BillingFrequency = 'one_time' | 'monthly' | 'quarterly' | 'annual';

export const CONTRACT_STATUS_LABELS: Record<ContractEffectiveStatus, string> = {
  active: 'Vigente',
  expiring: 'Por renovar',
  expired: 'Vencido',
  cancelled: 'Cancelado',
  renewed: 'Renovado',
};

export const BILLING_LABELS: Record<BillingFrequency, string> = {
  one_time: 'Pago único',
  monthly: 'Mensual',
  quarterly: 'Trimestral',
  annual: 'Anual',
};

export interface Contract {
  id: string;
  folio: string;
  client_id: string;
  client_name: string;
  quote_id: string | null;
  quote_folio: string | null;
  owner_user_id: string;
  owner_name: string;
  title: string;
  start_date: string;
  end_date: string;
  amount: number | string;
  currency: string;
  billing_frequency: BillingFrequency;
  renewal_notice_days: number;
  auto_renew: boolean;
  terms: string | null;
  status: ContractStatus;
  effective_status: ContractEffectiveStatus;
  days_to_end: number;
  cancel_reason: string | null;
  renewed_from_id: string | null;
  renewed_by_id: string | null;
  open_renewal_id: string | null;
  created_at: string;
}

export interface SaveContractRequest {
  client_id: string;
  quote_id: string | null;
  owner_user_id: string | null;
  title: string;
  start_date: string;
  end_date: string;
  amount: number;
  currency: string | null;
  billing_frequency: BillingFrequency;
  renewal_notice_days: number;
  auto_renew: boolean;
  terms: string | null;
}

export type RenewalStatus = 'pending' | 'in_progress' | 'completed' | 'cancelled';

export const RENEWAL_STATUS_LABELS: Record<RenewalStatus, string> = {
  pending: 'Pendiente',
  in_progress: 'En proceso',
  completed: 'Renovado',
  cancelled: 'No se renovó',
};

export interface Renewal {
  id: string | null;
  contract_id: string;
  contract_folio: string;
  contract_title: string;
  client_id: string;
  client_name: string;
  end_date: string;
  days_to_end: number;
  amount: number | string;
  currency: string;
  owner_name: string;
  status: RenewalStatus;
  notes: string | null;
  outcome_notes: string | null;
  new_contract_id: string | null;
  completed_at: string | null;
}

export type TicketStatus = 'open' | 'in_progress' | 'resolved' | 'closed';
export type TicketPriority = 'low' | 'normal' | 'high' | 'urgent';
export type TicketCategory = 'support' | 'incident' | 'request' | 'warranty' | 'other';

export const TICKET_STATUS_LABELS: Record<TicketStatus, string> = {
  open: 'Abierto',
  in_progress: 'En proceso',
  resolved: 'Resuelto',
  closed: 'Cerrado',
};

export const TICKET_PRIORITY_LABELS: Record<TicketPriority, string> = {
  low: 'Baja',
  normal: 'Normal',
  high: 'Alta',
  urgent: 'Urgente',
};

export const TICKET_CATEGORY_LABELS: Record<TicketCategory, string> = {
  support: 'Soporte',
  incident: 'Incidencia',
  request: 'Solicitud',
  warranty: 'Garantía',
  other: 'Otro',
};

export interface TicketComment {
  id: string;
  user_id: string;
  user_name: string;
  body: string;
  is_internal: boolean;
  status_change: string | null;
  created_at: string;
}

export interface Ticket {
  id: string;
  folio: string;
  client_id: string;
  client_name: string;
  contract_id: string | null;
  contract_folio: string | null;
  contact_id: string | null;
  contact_name: string | null;
  title: string;
  description: string | null;
  category: TicketCategory;
  priority: TicketPriority;
  status: TicketStatus;
  assignee_user_id: string | null;
  assignee_name: string | null;
  reporter_name: string;
  due_date: string | null;
  is_overdue: boolean;
  resolved_at: string | null;
  closed_at: string | null;
  comments_count: number;
  created_at: string;
  updated_at: string;
}

export interface TicketDetail extends Ticket {
  comments: TicketComment[];
}

export interface SaveTicketRequest {
  client_id: string;
  contract_id: string | null;
  contact_id: string | null;
  title: string;
  description: string | null;
  category: TicketCategory;
  priority: TicketPriority;
  assignee_user_id: string | null;
  due_date: string | null;
}

export type DocumentEntity = 'client' | 'lead' | 'opportunity' | 'contract' | 'ticket';

export interface CrmDocument {
  id: string;
  entity_type: DocumentEntity;
  entity_id: string;
  filename: string;
  content_type: string;
  size: number;
  description: string | null;
  uploaded_by: string | null;
  created_at: string;
}

/** Documentos aceptados (mismos que valida el servidor). */
export const DOCUMENT_ACCEPT = [
  'application/pdf',
  'image/jpeg',
  'image/png',
  'image/webp',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  'application/msword',
  'application/vnd.ms-excel',
  'text/plain',
  'text/csv',
].join(',');

export interface ClientHistory {
  client_id: string;
  contacts: number;
  opportunities?: { id: string; name: string; stage: string; amount: string; currency: string; closed: boolean; date: string }[];
  quotes?: { id: string; folio: string; status: string; total: string; currency: string; date: string }[];
  contracts?: { id: string; folio: string; title: string; status: ContractEffectiveStatus; end_date: string; amount: string; currency: string }[];
  tickets?: { id: string; folio: string; title: string; status: TicketStatus; priority: TicketPriority; date: string }[];
  activities?: { id: string; title: string; type: string; status: string; date: string }[];
}
