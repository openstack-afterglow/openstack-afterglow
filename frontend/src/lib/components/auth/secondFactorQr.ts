import QRCode from 'qrcode';

/** Local QR symbol, including the four-module quiet zone. Never build a URL from the URI. */
export function secondFactorQr(uri: string): { size: number; path: string } {
	const { modules } = QRCode.create(uri, { errorCorrectionLevel: 'M' });
	let path = '';
	for (let y = 0; y < modules.size; y++) {
		for (let x = 0; x < modules.size; x++) {
			if (modules.get(y, x)) path += `M${x + 4},${y + 4}h1v1h-1z`;
		}
	}
	return { size: modules.size + 8, path };
}
