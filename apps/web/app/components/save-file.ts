/** Lets the browser save a file under this name, with today's date in it. */
export function saveFile(file: Blob, name: string, extension: string): string {
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  // The Swedish format is the ISO one, in local time.
  const day = new Date().toLocaleDateString("sv-SE");
  link.download = `${name}-${day}.${extension}`;
  link.click();
  // Some browsers read the file only after this function returns.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
  return link.download;
}
