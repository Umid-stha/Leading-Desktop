export function formatSize(bytes: number): string {
  return `${(bytes / 1024).toFixed(2)} KB`;
}
