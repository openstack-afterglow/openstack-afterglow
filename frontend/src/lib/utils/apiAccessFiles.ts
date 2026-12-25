import type { ApiEndpoints } from '$lib/types/apiAccess';

export interface ApiAccessFile { name: string; content: string }

/** A JSON string is also a valid double-quoted YAML scalar. */
const yaml = (value: string) => JSON.stringify(value);
const shell = (value: string) => `'${value.replaceAll("'", `'\\''`)}'`;
/** An INI value ends at the line end; nothing the server sends may start another line. */
const ini = (value: string) => value.replace(/[\r\n]+/g, ' ');

/** Files for OpenStack tools. Empty when no public Keystone address is known: they could not work. */
export function applicationFiles(endpoints: ApiEndpoints, id: string, secret: string): ApiAccessFile[] {
	if (!endpoints.auth_url) return [];
	return [
		{
			name: 'clouds.yaml',
			content: [
				'clouds:',
				'  afterglow:',
				'    auth_type: v3applicationcredential',
				'    auth:',
				`      auth_url: ${yaml(endpoints.auth_url)}`,
				`      application_credential_id: ${yaml(id)}`,
				`      application_credential_secret: ${yaml(secret)}`,
				...(endpoints.region ? [`    region_name: ${yaml(endpoints.region)}`] : []),
				'    interface: public',
				'    identity_api_version: 3',
				'',
			].join('\n'),
		},
		{
			name: 'openrc.sh',
			content: [
				// Values of an earlier sign-in in the same shell would conflict with these.
				'unset OS_USERNAME OS_PASSWORD OS_TOKEN OS_USER_ID OS_USER_DOMAIN_ID OS_USER_DOMAIN_NAME',
				'unset OS_PROJECT_ID OS_PROJECT_NAME OS_PROJECT_DOMAIN_ID OS_PROJECT_DOMAIN_NAME OS_DOMAIN_ID OS_DOMAIN_NAME',
				'export OS_AUTH_TYPE=v3applicationcredential',
				`export OS_AUTH_URL=${shell(endpoints.auth_url)}`,
				`export OS_APPLICATION_CREDENTIAL_ID=${shell(id)}`,
				`export OS_APPLICATION_CREDENTIAL_SECRET=${shell(secret)}`,
				...(endpoints.region ? [`export OS_REGION_NAME=${shell(endpoints.region)}`] : []),
				'export OS_INTERFACE=public',
				'export OS_IDENTITY_API_VERSION=3',
				'',
			].join('\n'),
		},
	];
}

/** A profile for ~/.aws/config. Afterglow itself signs for the region "default" with path addressing. */
export function accessKeyFiles(endpoints: ApiEndpoints, access: string, secret: string): ApiAccessFile[] {
	if (!endpoints.s3_url) return [];
	return [{
		name: 'aws-config',
		content: [
			'[profile afterglow]',
			`aws_access_key_id = ${ini(access)}`,
			`aws_secret_access_key = ${ini(secret)}`,
			'region = default',
			`endpoint_url = ${ini(endpoints.s3_url)}`,
			's3 =',
			'    addressing_style = path',
			'',
		].join('\n'),
	}];
}
