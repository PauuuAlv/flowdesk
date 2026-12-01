import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import {
  ClientHistory,
  Contract,
  ConvertLeadRequest,
  CrmDocument,
  DocumentEntity,
  Lead,
  LeadPipeline,
  LeadStatus,
  Renewal,
  SaveContractRequest,
  SaveLeadRequest,
  SaveTicketRequest,
  Ticket,
  TicketDetail,
  TicketStatus,
} from '../models/crm-service.models';

function params(values: Record<string, string | boolean | null | undefined>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(values)
      .filter(([, v]) => v !== null && v !== undefined && v !== '' && v !== false)
      .map(([k, v]) => [k, String(v)]),
  );
}

export interface UserOption {
  id: string;
  name: string;
}

/** Personas activas de la empresa (para elegir responsable). */
@Injectable({ providedIn: 'root' })
export class UserOptionsService {
  private readonly http = inject(HttpClient);
  options(): Observable<UserOption[]> {
    return this.http.get<UserOption[]>('/api/users/options');
  }
}

@Injectable({ providedIn: 'root' })
export class LeadService {
  private readonly http = inject(HttpClient);

  list(): Observable<Lead[]> {
    return this.http.get<Lead[]>('/api/leads');
  }
  get(id: string): Observable<Lead> {
    return this.http.get<Lead>(`/api/leads/${id}`);
  }
  save(body: SaveLeadRequest, id?: string): Observable<Lead> {
    return id ? this.http.patch<Lead>(`/api/leads/${id}`, body) : this.http.post<Lead>('/api/leads', body);
  }
  /** Pipeline de prospectos con sus etapas (columnas del tablero). */
  pipeline(): Observable<LeadPipeline> {
    return this.http.get<LeadPipeline>('/api/leads/pipeline');
  }
  /** Mueve el prospecto a una etapa abierta (también reactiva uno descartado). */
  setStage(id: string, stageId: string): Observable<Lead> {
    return this.http.post<Lead>(`/api/leads/${id}/stage`, { stage_id: stageId });
  }
  /** Descartar (con motivo) o reactivar (vuelve a la primera etapa). */
  setStatus(id: string, status: Exclude<LeadStatus, 'converted'>, reason: string | null = null): Observable<Lead> {
    return this.http.post<Lead>(`/api/leads/${id}/status`, { status, reason });
  }
  convert(id: string, body: ConvertLeadRequest): Observable<Lead> {
    return this.http.post<Lead>(`/api/leads/${id}/convert`, body);
  }
}

@Injectable({ providedIn: 'root' })
export class ContractService {
  private readonly http = inject(HttpClient);

  list(filters: { clientId?: string; quoteId?: string } = {}): Observable<Contract[]> {
    return this.http.get<Contract[]>('/api/contracts', { params: params({ client_id: filters.clientId, quote_id: filters.quoteId }) });
  }
  get(id: string): Observable<Contract> {
    return this.http.get<Contract>(`/api/contracts/${id}`);
  }
  save(body: SaveContractRequest, id?: string): Observable<Contract> {
    return id ? this.http.patch<Contract>(`/api/contracts/${id}`, body) : this.http.post<Contract>('/api/contracts', body);
  }
  cancel(id: string, reason: string): Observable<Contract> {
    return this.http.post<Contract>(`/api/contracts/${id}/cancel`, { reason });
  }
  renewals(): Observable<Renewal[]> {
    return this.http.get<Renewal[]>('/api/renewals');
  }
  startRenewal(id: string, notes: string | null): Observable<Renewal> {
    return this.http.post<Renewal>(`/api/contracts/${id}/renewals`, { notes });
  }
  completeRenewal(id: string, renewalId: string, body: { start_date: string; end_date: string; amount: number; notes: string | null }): Observable<Contract> {
    return this.http.post<Contract>(`/api/contracts/${id}/renewals/${renewalId}/complete`, body);
  }
  cancelRenewal(id: string, renewalId: string, reason: string): Observable<Renewal> {
    return this.http.post<Renewal>(`/api/contracts/${id}/renewals/${renewalId}/cancel`, { reason });
  }
}

@Injectable({ providedIn: 'root' })
export class TicketService {
  private readonly http = inject(HttpClient);

  list(filters: { clientId?: string; mine?: boolean } = {}): Observable<Ticket[]> {
    return this.http.get<Ticket[]>('/api/tickets', { params: params({ client_id: filters.clientId, mine: filters.mine }) });
  }
  get(id: string): Observable<TicketDetail> {
    return this.http.get<TicketDetail>(`/api/tickets/${id}`);
  }
  save(body: SaveTicketRequest, id?: string): Observable<TicketDetail> {
    return id ? this.http.patch<TicketDetail>(`/api/tickets/${id}`, body) : this.http.post<TicketDetail>('/api/tickets', body);
  }
  comment(id: string, body: string, isInternal: boolean, status: TicketStatus | null): Observable<TicketDetail> {
    return this.http.post<TicketDetail>(`/api/tickets/${id}/comments`, { body, is_internal: isInternal, status });
  }
}

@Injectable({ providedIn: 'root' })
export class DocumentService {
  private readonly http = inject(HttpClient);

  list(entityType: DocumentEntity, entityId: string): Observable<CrmDocument[]> {
    return this.http.get<CrmDocument[]>('/api/documents', { params: { entity_type: entityType, entity_id: entityId } });
  }
  upload(entityType: DocumentEntity, entityId: string, file: File, description: string | null): Observable<CrmDocument> {
    const body = new FormData();
    body.append('entity_type', entityType);
    body.append('entity_id', entityId);
    if (description) body.append('description', description);
    body.append('file', file, file.name);
    return this.http.post<CrmDocument>('/api/documents', body);
  }
  file(id: string): Observable<Blob> {
    return this.http.get(`/api/documents/${id}/file`, { responseType: 'blob' });
  }
  delete(id: string): Observable<void> {
    return this.http.delete<void>(`/api/documents/${id}`);
  }
  clientHistory(clientId: string): Observable<ClientHistory> {
    return this.http.get<ClientHistory>(`/api/clients/${clientId}/history`);
  }
}
