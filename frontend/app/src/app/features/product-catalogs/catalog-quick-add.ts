import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, input, OnInit, output, signal } from '@angular/core';
import { Observable } from 'rxjs';

import { Brand, MeasurementUnit, ProductCategory, ProductType } from '../../core/models/product.models';
import { ProductService } from '../../core/services/product.service';

export type QuickCatalogKind = 'unit' | 'brand' | 'category';
export type QuickCatalogItem = MeasurementUnit | Brand | ProductCategory;

const TITLES: Record<QuickCatalogKind, string> = {
  unit: 'Nueva unidad de medida',
  brand: 'Nueva marca',
  category: 'Nueva categoría',
};

/**
 * Alta rápida de una unidad de medida, marca o categoría sin salir del
 * formulario (producto, servicio, o registrar un concepto en el catálogo).
 * Al crearla la devuelve para que el formulario la deje seleccionada.
 */
@Component({
  selector: 'app-catalog-quick-add',
  templateUrl: './catalog-quick-add.html',
  styleUrl: './catalog-quick-add.scss',
})
export class CatalogQuickAdd implements OnInit {
  private readonly service = inject(ProductService);

  readonly kind = input.required<QuickCatalogKind>();
  /** Tipo propuesto para una unidad nueva (el del producto o servicio que se captura). */
  readonly itemType = input<ProductType>('product');

  readonly created = output<QuickCatalogItem>();
  readonly cancelled = output<void>();

  readonly name = signal('');
  readonly abbreviation = signal('');
  readonly type = signal<ProductType>('product');
  readonly allowsFractions = signal(false);
  readonly description = signal('');
  readonly error = signal('');
  readonly saving = signal(false);

  ngOnInit(): void {
    this.type.set(this.itemType());
  }

  get title(): string {
    return TITLES[this.kind()];
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  save(): void {
    const name = this.name().trim().replace(/\s+/g, ' ');
    const abbreviation = this.abbreviation().trim();
    if (name.length < 2 || (this.kind() === 'unit' && !abbreviation)) {
      this.error.set(this.kind() === 'unit' ? 'Escribe el nombre y la abreviatura.' : 'Escribe un nombre de al menos 2 caracteres.');
      return;
    }
    const description = this.description().trim() || null;
    const request: Observable<QuickCatalogItem> =
      this.kind() === 'unit'
        ? this.service.createUnit({ name, abbreviation, item_type: this.type(), allows_fractions: this.allowsFractions() })
        : this.kind() === 'brand'
          ? this.service.createBrand({ name, description })
          : this.service.createCategory({ name, description });
    this.saving.set(true);
    this.error.set('');
    request.subscribe({
      next: (item) => {
        this.saving.set(false);
        this.created.emit(item);
      },
      error: (e: HttpErrorResponse) => {
        this.saving.set(false);
        this.error.set(
          e.status === 409
            ? 'Ya existe uno con ese nombre. Búscalo en la lista (puede estar inactivo en el catálogo).'
            : e.status === 403
              ? 'No tienes permiso para agregar elementos al catálogo.'
              : 'No fue posible guardarlo. Intenta nuevamente.',
        );
      },
    });
  }
}
