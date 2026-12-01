import { HttpClient, HttpErrorResponse, HttpResponse } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { catchError, map, Observable, throwError } from 'rxjs';
import { PERMISSIONS, PermissionCode } from '../models/permission.models';

/** Módulos que se pueden exportar e importar en CSV ('all' = toda la empresa en ZIP). */
export type DataEntity =
  | 'units'
  | 'brands'
  | 'categories'
  | 'products'
  | 'services'
  | 'clients'
  | 'pipelines'
  | 'opportunities'
  | 'activities'
  | 'quotes'
  | 'suppliers'
  | 'supplier_prices'
  | 'purchase_orders'
  | 'supplier_payments'
  | 'stock'
  | 'leads'
  | 'contracts'
  | 'tickets'
  | 'client_payments'
  | 'expenses'
  | 'deliveries'
  | 'inventory_movements'
  | 'commissions';

export interface DataEntityInfo {
  key: DataEntity;
  label: string;
  /** Permiso para exportar y permisos adicionales para importar (igual que el backend). */
  view: PermissionCode;
  import: PermissionCode[];
  hint: string;
  /** Registros que genera el sistema: se exportan pero no se importan. */
  exportOnly?: boolean;
}

export const DATA_ENTITIES: DataEntityInfo[] = [
  { key: 'units', label: 'Unidades de medida', view: PERMISSIONS.productsView, import: [PERMISSIONS.productsUpdate],
    hint: 'Se identifican por su clave; si no la indicas se genera a partir del nombre.' },
  { key: 'brands', label: 'Marcas', view: PERMISSIONS.productsView, import: [PERMISSIONS.productsUpdate],
    hint: 'Se identifican por su nombre.' },
  { key: 'categories', label: 'Categorías', view: PERMISSIONS.productsView, import: [PERMISSIONS.productsUpdate],
    hint: 'Se identifican por su nombre.' },
  { key: 'products', label: 'Productos', view: PERMISSIONS.productsView,
    import: [PERMISSIONS.productsCreate, PERMISSIONS.productsUpdate],
    hint: 'Se identifican por su código. La unidad debe existir; las marcas y categorías nuevas se crean solas.' },
  { key: 'services', label: 'Servicios', view: PERMISSIONS.productsView,
    import: [PERMISSIONS.productsCreate, PERMISSIONS.productsUpdate],
    hint: 'Se identifican por su código. La unidad debe existir; las marcas y categorías nuevas se crean solas.' },
  { key: 'clients', label: 'Clientes', view: PERMISSIONS.clientsView,
    import: [PERMISSIONS.clientsCreate, PERMISSIONS.clientsUpdate], hint: 'Se identifican por su correo.' },
  { key: 'pipelines', label: 'Pipelines y etapas', view: PERMISSIONS.opportunitiesView,
    import: [PERMISSIONS.opportunitiesUpdate],
    hint: 'Una fila por etapa. Un pipeline nuevo necesita al menos una etapa normal, una Ganada y una Perdida.' },
  { key: 'opportunities', label: 'Oportunidades', view: PERMISSIONS.opportunitiesView,
    import: [PERMISSIONS.opportunitiesCreate, PERMISSIONS.opportunitiesUpdate],
    hint: 'Con ID se actualizan; sin ID se crean. El cliente se indica por su correo.' },
  { key: 'activities', label: 'Actividades', view: PERMISSIONS.activitiesView,
    import: [PERMISSIONS.activitiesCreate, PERMISSIONS.activitiesUpdate],
    hint: 'Con ID se actualizan; sin ID se crean. Las fechas usan el formato AAAA-MM-DD HH:MM.' },
  { key: 'quotes', label: 'Cotizaciones', view: PERMISSIONS.quotesView,
    import: [PERMISSIONS.quotesCreate, PERMISSIONS.quotesUpdate],
    hint: 'Una fila por partida; las filas con el mismo folio forman una cotización. Si sus partidas ya tienen compras o entregas, se conservan.' },
  { key: 'suppliers', label: 'Proveedores', view: PERMISSIONS.suppliersView,
    import: [PERMISSIONS.suppliersCreate, PERMISSIONS.suppliersUpdate],
    hint: 'Se identifican por su RFC (o por su nombre si no tienen RFC).' },
  { key: 'supplier_prices', label: 'Precios de proveedores', view: PERMISSIONS.suppliersView,
    import: [PERMISSIONS.suppliersUpdate],
    hint: 'Una fila por proveedor y producto: costo, clave del proveedor, días de entrega y pedido mínimo.' },
  { key: 'purchase_orders', label: 'Órdenes de compra', view: PERMISSIONS.purchaseOrdersView,
    import: [PERMISSIONS.purchaseOrdersCreate, PERMISSIONS.purchaseOrdersUpdate],
    hint: 'Una fila por partida. Se crean como borrador; las ya enviadas o recibidas no se modifican.' },
  { key: 'supplier_payments', label: 'Pagos a proveedores', view: PERMISSIONS.paymentsView,
    import: [PERMISSIONS.paymentsCreate],
    hint: 'Por folio de la orden. Solo se agregan; uno con la misma referencia (o fecha y monto) se omite.' },
  { key: 'stock', label: 'Existencias de inventario', view: PERMISSIONS.inventoryView,
    import: [PERMISSIONS.inventoryAdjust],
    hint: 'Por código de producto. Si la existencia cambia se registra un ajuste por conteo en el kárdex.' },
  { key: 'inventory_movements', label: 'Kárdex de inventario', view: PERMISSIONS.inventoryView, import: [],
    hint: 'Historial de entradas, salidas y ajustes. Solo exportación.', exportOnly: true },
  { key: 'deliveries', label: 'Entregas', view: PERMISSIONS.deliveriesView, import: [],
    hint: 'Una fila por partida entregada o programada. Solo exportación.', exportOnly: true },
  { key: 'leads', label: 'Prospectos', view: PERMISSIONS.leadsView,
    import: [PERMISSIONS.leadsCreate, PERMISSIONS.leadsUpdate],
    hint: 'Se identifican por su correo (o nombre y empresa). La conversión se hace desde el sistema.' },
  { key: 'contracts', label: 'Contratos', view: PERMISSIONS.contractsView,
    import: [PERMISSIONS.contractsCreate, PERMISSIONS.contractsUpdate],
    hint: 'Con folio se actualizan; sin folio se crean. El cliente se indica por su correo.' },
  { key: 'tickets', label: 'Tickets de soporte', view: PERMISSIONS.ticketsView,
    import: [PERMISSIONS.ticketsCreate, PERMISSIONS.ticketsUpdate],
    hint: 'Con folio se actualizan; sin folio se crean. El seguimiento (comentarios) no se importa.' },
  { key: 'client_payments', label: 'Cobros de clientes', view: PERMISSIONS.collectionsView,
    import: [PERMISSIONS.collectionsCreate],
    hint: 'Por folio de la cotización aceptada. Solo se agregan, sin duplicar ni exceder el saldo.' },
  { key: 'expenses', label: 'Gastos de operación', view: PERMISSIONS.profitabilityView,
    import: [PERMISSIONS.expensesManage],
    hint: 'Por folio de la cotización aceptada. Uno igual (fecha, monto y concepto) se omite.' },
  { key: 'commissions', label: 'Comisiones liquidadas', view: PERMISSIONS.profitabilityView, import: [],
    hint: 'Liquidaciones y anulaciones de comisiones. Solo exportación.', exportOnly: true },
];

export interface ImportResult {
  applied: boolean;
  created: number;
  updated: number;
  entities: { entity: string; label: string; rows: number; created: number; updated: number }[];
  errors: { file: string; row: number; message: string }[];
  error_count: number;
}

@Injectable({ providedIn: 'root' })
export class DataTransferService {
  private readonly http = inject(HttpClient);

  private base(entity: DataEntity | 'all') {
    return entity === 'all' ? '/api/data-transfer' : `/api/data-transfer/${entity}`;
  }

  /** Descarga el CSV (o el ZIP de toda la empresa). */
  export(entity: DataEntity | 'all'): Observable<void> {
    return this.download(`${this.base(entity)}/export`, entity === 'all' ? 'flowdesk.zip' : `${entity}.csv`);
  }

  template(entity: DataEntity): Observable<void> {
    return this.download(`${this.base(entity)}/template`, `${entity}_plantilla.csv`);
  }

  import(entity: DataEntity | 'all', file: File): Observable<ImportResult> {
    const body = new FormData();
    body.append('file', file);
    return this.http.post<ImportResult>(`${this.base(entity)}/import`, body).pipe(
      catchError((error: HttpErrorResponse) => {
        const detail = error.error?.detail;
        const message =
          typeof detail?.message === 'string'
            ? detail.message
            : error.status === 413
              ? 'El archivo es demasiado grande.'
              : error.status === 403
                ? 'No tienes permiso para importar esta información.'
                : 'No fue posible importar el archivo.';
        return throwError(() => new Error(message));
      }),
    );
  }

  private download(url: string, fallbackName: string): Observable<void> {
    return this.http.get(url, { observe: 'response', responseType: 'blob' }).pipe(
      map((response: HttpResponse<Blob>) => {
        const header = response.headers.get('Content-Disposition') ?? '';
        const name = /filename="?([^"]+)"?/.exec(header)?.[1] ?? fallbackName;
        const link = document.createElement('a');
        link.href = URL.createObjectURL(response.body as Blob);
        link.download = name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      }),
    );
  }
}
