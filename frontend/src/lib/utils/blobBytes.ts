/** Blob.arrayBuffer 가 없는 런타임(구형 Safari, jsdom)에서도 바이트를 읽는다. */
export function blobBytes(blob: Blob, failureMessage = 'Blob read failed'): Promise<ArrayBuffer> {
	if (typeof blob.arrayBuffer === 'function') return blob.arrayBuffer();
	const { promise, resolve, reject } = Promise.withResolvers<ArrayBuffer>();
	const reader = new FileReader();
	reader.onload = () => resolve(reader.result as ArrayBuffer);
	reader.onerror = () => reject(reader.error ?? new Error(failureMessage));
	reader.readAsArrayBuffer(blob);
	return promise;
}
