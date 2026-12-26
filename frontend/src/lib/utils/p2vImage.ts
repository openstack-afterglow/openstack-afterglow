import { blobBytes } from './blobBytes';

export type P2vDiskFormat = 'raw' | 'qcow2';
export type P2vImageProblem = 'notWholeDisk' | 'notQcow2' | 'externalReference';

const HEADER_BYTES = 512;
const QCOW2_MAGIC = 0x514649fb;

/** Reads only the header so an unusable file is refused before a long upload. The server repeats this check. */
export async function p2vImageProblem(file: File, format: P2vDiskFormat): Promise<P2vImageProblem | null> {
	const buffer = await blobBytes(file.slice(0, HEADER_BYTES));
	if (buffer.byteLength < HEADER_BYTES) return format === 'raw' ? 'notWholeDisk' : 'notQcow2';
	const header = new DataView(buffer);
	const isQcow2 = header.getUint32(0) === QCOW2_MAGIC;
	if (format === 'raw') {
		// MBR disks and the protective MBR of GPT disks both end sector 0 with 55AA.
		return !isQcow2 && header.getUint16(510) === 0x55aa ? null : 'notWholeDisk';
	}
	if (!isQcow2) return 'notQcow2';
	const externalData = header.getUint32(4) >= 3 && (header.getUint32(76) & 4) !== 0;
	return header.getBigUint64(8) !== 0n || externalData ? 'externalReference' : null;
}
