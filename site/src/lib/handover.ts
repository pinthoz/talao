// A photo dropped on another view, handed to the reading page when it opens.
let waiting: File | null = null;

export function handOver(file: File): void {
  waiting = file;
}

/** The photo handed over, once. */
export function takeHandedOver(): File | null {
  const file = waiting;
  waiting = null;
  return file;
}
