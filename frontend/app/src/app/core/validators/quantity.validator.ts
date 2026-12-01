import { HttpErrorResponse } from '@angular/common/http';
import { AbstractControl, ValidationErrors, ValidatorFn } from '@angular/forms';

/**
 * Cantidades según la unidad de medida: una unidad admite fracciones (hora,
 * kilo) o solo unidades completas (pieza, licencia). Misma regla que
 * backend/app/services/quantities.py.
 */

/** Paso del campo numérico: de 1 en 1 para unidades completas. */
export function quantityStep(allowsFractions: boolean): string {
  return allowsFractions ? '0.01' : '1';
}

/** Mínimo del campo de cantidad. */
export function quantityMin(allowsFractions: boolean): string {
  return allowsFractions ? '0.01' : '1';
}

/** Error `wholeNumber` si el valor tiene decimales. Vacío se deja a `required`. */
export const wholeNumberValidator: ValidatorFn = (control: AbstractControl): ValidationErrors | null => {
  const value = control.value;
  if (value === null || value === undefined || value === '') return null;
  return Number.isInteger(Number(value)) ? null : { wholeNumber: true };
};

/** Agrega o quita la regla de enteros en un control según la unidad. */
export function applyQuantityRule(control: AbstractControl, allowsFractions: boolean): void {
  if (allowsFractions) control.removeValidators(wholeNumberValidator);
  else if (!control.hasValidator(wholeNumberValidator)) control.addValidators(wholeNumberValidator);
  control.updateValueAndValidity({ emitEvent: false });
}

/** Mensaje del backend cuando una cantidad con decimales no la admite la unidad. */
export function fractionalQuantityMessage(error: HttpErrorResponse): string | null {
  const detail = error.error?.detail;
  return detail?.code === 'FRACTIONAL_QUANTITY' ? (detail.message as string) : null;
}
