import { Component, input, output } from '@angular/core';

/** Concepto manual pendiente de decidir si se registra en el catálogo. */
export interface ManualConcept {
  /** Posición del concepto en el formulario. */
  index: number;
  description: string;
  /** Texto secundario: costo en una orden, precio en una cotización. */
  detail: string;
}

/**
 * Aviso al guardar un borrador con conceptos manuales: ofrece registrarlos
 * como producto o servicio o guardarlos tal cual. Lo usan cotizaciones y
 * órdenes de compra.
 */
@Component({
  selector: 'app-manual-concepts-review',
  templateUrl: './manual-concepts-review.html',
  styleUrls: ['./register-concept-dialog.scss', './manual-concepts-review.scss'],
})
export class ManualConceptsReview {
  readonly concepts = input.required<ManualConcept[]>();
  readonly saving = input(false);

  readonly register = output<number>();
  readonly saveAnyway = output<void>();
  readonly closed = output<void>();
}
