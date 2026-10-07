import { toPng } from 'html-to-image';

// Renders an already-mounted (off-screen is fine) DOM node to a PNG and
// triggers a browser download. backgroundColor is explicit (matches the
// certificate's own --bg) since html-to-image can otherwise leave
// transparent gaps around rounded corners/antialiasing in the exported PNG.
export async function downloadCertificateImage(node, filename) {
  const dataUrl = await toPng(node, { pixelRatio: 2, backgroundColor: '#0d0d0c' });
  const a = document.createElement('a');
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}
