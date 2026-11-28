import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { catchError, Observable, throwError } from 'rxjs';

import {
  SaveSupplierProductRequest,
  SaveSupplierRequest,
  Supplier,
  SupplierProduct,
  SupplierStatus,
} from '../models/supplier.models';

/** Convierte el error del backend en un código que la pantalla sabe explicar. */
function mapConflict<T>(code: string) {
  return catchError<T, Observable<T>>((error: HttpErrorResponse) =>
    throwError(
      () =>
        new Error(
          error.status === 409
            ? code
            : error.error?.detail?.code === 'FRACTIONAL_QUANTITY'
              ? 'FRACTIONAL_QUANTITY'
              : 'SAVE_FAILED',
        ),
    ),
  );
}

@Injectable({ providedIn: 'root' })
export class SupplierService {
  private readonly http = inject(HttpClient);

  list(): Observable<Supplier[]> {
    return this.http.get<Supplier[]>('/api/suppliers');
  }

  get(supplierId: string): Observable<Supplier> {
    return this.http.get<Supplier>(`/api/suppliers/${supplierId}`);
  }

  save(request: SaveSupplierRequest, supplierId?: string): Observable<Supplier> {
    const response = supplierId
      ? this.http.patch<Supplier>(`/api/suppliers/${supplierId}`, request)
      : this.http.post<Supplier>('/api/suppliers', request);
    return response.pipe(mapConflict<Supplier>('DUPLICATE_TAX_ID'));
  }

  updateStatus(supplierId: string, status: SupplierStatus): Observable<Supplier> {
    return this.http.patch<Supplier>(`/api/suppliers/${supplierId}/status`, { status });
  }

  /** Todos los costos de proveedores activos: qué proveedor surte qué producto. */
  offers(): Observable<SupplierProduct[]> {
    return this.http.get<SupplierProduct[]>('/api/suppliers/offers');
  }

  listProducts(supplierId: string): Observable<SupplierProduct[]> {
    return this.http.get<SupplierProduct[]>(`/api/suppliers/${supplierId}/products`);
  }

  /** Proveedores que surten un producto o servicio (ninguno, uno o varios). */
  listForProduct(productId: string): Observable<SupplierProduct[]> {
    return this.http.get<SupplierProduct[]>(`/api/products/${productId}/suppliers`);
  }

  saveProduct(
    supplierId: string,
    request: SaveSupplierProductRequest,
    itemId?: string,
  ): Observable<SupplierProduct> {
    const url = `/api/suppliers/${supplierId}/products`;
    const response = itemId
      ? this.http.patch<SupplierProduct>(`${url}/${itemId}`, request)
      : this.http.post<SupplierProduct>(url, request);
    return response.pipe(mapConflict<SupplierProduct>('DUPLICATE_PRODUCT'));
  }

  removeProduct(supplierId: string, itemId: string): Observable<void> {
    return this.http.delete<void>(`/api/suppliers/${supplierId}/products/${itemId}`);
  }
}
