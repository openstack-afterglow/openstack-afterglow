import { describe, expect, it } from 'vitest';
import { execFileSync } from 'node:child_process';
import { accessKeyFiles, applicationFiles } from './apiAccessFiles';

const endpoints = { auth_url: 'https://id.example.com/v3', region: 'RegionOne', s3_url: 'https://s3.example.com' };
const HOSTILE = `a'b"c$(touch x)\\d`;

describe('files for tools', () => {
	it('makes no file without a public address', () => {
		expect(applicationFiles({ ...endpoints, auth_url: null }, 'id', 'secret')).toEqual([]);
		expect(accessKeyFiles({ ...endpoints, s3_url: null }, 'access', 'secret')).toEqual([]);
	});

	it('writes a clouds.yaml that names the application kind and quotes every value', () => {
		const [clouds] = applicationFiles(endpoints, 'the-id', HOSTILE);
		expect(clouds.name).toBe('clouds.yaml');
		expect(clouds.content).toContain('auth_type: v3applicationcredential');
		expect(clouds.content).toContain('auth_url: "https://id.example.com/v3"');
		expect(clouds.content).toContain('application_credential_id: "the-id"');
		const secret = clouds.content.split('application_credential_secret: ')[1].split('\n')[0];
		expect(JSON.parse(secret)).toBe(HOSTILE);
		expect(clouds.content).not.toMatch(/username|password|project/);
	});

	it('writes an openrc that a shell reads back unchanged', () => {
		const openrc = applicationFiles(endpoints, 'the-id', HOSTILE)[1];
		const output = execFileSync('/bin/sh', ['-c', `${openrc.content}\nprintf '%s|%s|%s|%s' "$OS_AUTH_TYPE" "$OS_AUTH_URL" "$OS_APPLICATION_CREDENTIAL_SECRET" "\${OS_USERNAME-none}"`],
			{ env: { OS_USERNAME: 'old' } }).toString();
		expect(output).toBe(`v3applicationcredential|https://id.example.com/v3|${HOSTILE}|none`);
	});

	it('writes one AWS profile and no value can start another line', () => {
		const [profile] = accessKeyFiles(endpoints, 'agwkey', 'x\n[profile other]');
		expect(profile.content.match(/^\[/gm)).toHaveLength(1);
		expect(profile.content).toContain('endpoint_url = https://s3.example.com\n');
		expect(profile.content).toContain('aws_access_key_id = agwkey\n');
	});
});
