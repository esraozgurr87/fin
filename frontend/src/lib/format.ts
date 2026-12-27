/** A share count without float residue: 0.1 + 0.2 is shown as 0.3. */
export function formatQuantity(quantity: number): string {
  return String(Number(quantity.toPrecision(10)));
}
