// URL validation and SSRF prevention utilities.

// [S1] Explicit host allowlist (exact match).
const ALLOWED_HOSTS = ['youtu.be', 'youtube.com', 'www.youtube.com', 'm.youtube.com'] as const;

const ALLOWED_HOST_SUFFIXES = [
  '.youtube.com',
  '.s3.amazonaws.com',
] as const;

// [S2] Allowed URL schemes.
const ALLOWED_SCHEMES = ['http:', 'https:'] as const;

/** Returns true if the given IP address is a private/reserved address. */
export function isPrivateIP(ip: string): boolean {
  // IPv6 loopback
  if (ip === '::1') return true;

  // [N1] IPv6 unique local (fd00::/8) — require hex digit after 'fd'
  const lower = ip.toLowerCase();
  if (lower.startsWith('fd') && /^fd[0-9a-f]/.test(lower)) return true;

  // [SEC-M1] IPv4-mapped IPv6 (::ffff:x.x.x.x) — extract IPv4 and recurse
  if (lower.startsWith('::ffff:')) {
    const v4part = ip.slice(7); // after '::ffff:'
    return isPrivateIP(v4part);
  }

  // IPv4
  const parts = ip.split('.');
  if (parts.length === 4) {
    const [a, b] = parts.map(Number);
    // [SEC-M1] 0.0.0.0
    if (a === 0 && b === 0 && Number(parts[2]) === 0 && Number(parts[3]) === 0) return true;
    // 127.0.0.0/8
    if (a === 127) return true;
    // 10.0.0.0/8
    if (a === 10) return true;
    // 172.16.0.0/12
    if (a === 172 && b !== undefined && b >= 16 && b <= 31) return true;
    // 192.168.0.0/16
    if (a === 192 && b === 168) return true;
    // [SEC-M1] 169.254.0.0/16 (link-local)
    if (a === 169 && b === 254) return true;
    // [SEC-M1] 100.64.0.0/10 (CGN / Shared Address Space)
    if (a === 100 && b !== undefined && b >= 64 && b <= 127) return true;
  }

  return false;
}

/** Returns true if the URL is an allowed source (YouTube, S3, etc.). */
export function isAllowedUrl(url: string): boolean {
  // Allow s3:// scheme
  if (url.startsWith('s3://')) return true;

  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return false;
  }

  // [S2] Only allowed schemes
  if (!(ALLOWED_SCHEMES as readonly string[]).includes(parsed.protocol)) return false;

  // Reject private IPs
  if (isPrivateIP(parsed.hostname)) return false;

  // Check exact host match
  if ((ALLOWED_HOSTS as readonly string[]).includes(parsed.hostname)) return true;

  // Check suffix match
  for (const suffix of ALLOWED_HOST_SUFFIXES) {
    if (parsed.hostname === suffix.slice(1) || parsed.hostname.endsWith(suffix)) return true;
  }

  return false;
}

/** Determine which CLI tool to use for a given source URL. */
export function resolveToolForUrl(url: string): 'yt-dlp' | 'aws' {
  if (url.startsWith('s3://')) return 'aws';

  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    throw new Error(`Invalid URL: ${url}`);
  }

  const host = parsed.hostname;
  if (host === 'youtu.be' || host.endsWith('.youtube.com') || host === 'youtube.com') {
    return 'yt-dlp';
  }
  if (host.endsWith('.s3.amazonaws.com')) {
    return 'aws';
  }

  throw new Error(`Cannot determine tool for URL: ${url}`);
}

/** Convert an S3 HTTPS URL to s3:// format. Passthrough if already s3://. */
export function normalizeS3Url(url: string): string {
  if (url.startsWith('s3://')) return url;

  const parsed = new URL(url);
  // https://bucket.s3.amazonaws.com/key → s3://bucket/key
  const match = parsed.hostname.match(/^(.+)\.s3\.amazonaws\.com$/);
  if (match) {
    const bucket = match[1];
    const key = parsed.pathname.slice(1); // remove leading /
    return `s3://${bucket}/${key}`;
  }

  return url;
}

/** Redact secrets from stderr output and truncate to max length. */
export function sanitizeStderr(stderr: string, maxLen = 500): string {
  let result = stderr;

  // Redact AWS key patterns
  result = result.replace(
    /AWS_ACCESS_KEY_ID\s*=\s*\S+/gi,
    'AWS_ACCESS_KEY_ID=[REDACTED]',
  );
  result = result.replace(
    /AWS_SECRET_ACCESS_KEY\s*=\s*\S+/gi,
    'AWS_SECRET_ACCESS_KEY=[REDACTED]',
  );

  // [SEC-S1] Redact additional AWS/session patterns
  result = result.replace(
    /AWS_SESSION_TOKEN\s*=\s*\S+/gi,
    'AWS_SESSION_TOKEN=[REDACTED]',
  );
  result = result.replace(
    /X-Amz-Security-Token[=:\s]+\S+/gi,
    'X-Amz-Security-Token=[REDACTED]',
  );
  result = result.replace(
    /X-Amz-Credential[=:\s]+\S+/gi,
    'X-Amz-Credential=[REDACTED]',
  );
  result = result.replace(
    /Cookie[:\s]+\S+/gi,
    'Cookie: [REDACTED]',
  );

  // [R2] Redact AWS Signature
  result = result.replace(
    /Signature[=]\S+/gi,
    'Signature=[REDACTED]',
  );

  // Redact Authorization Bearer tokens
  result = result.replace(
    /Authorization:\s*Bearer\s+\S+/gi,
    'Authorization: Bearer [REDACTED]',
  );

  // [N3] Redact generic token/secret patterns (exclude 'key' to avoid S3 key path false positives)
  result = result.replace(
    /(?:token|secret|password)\s*[=:]\s*\S+/gi,
    (match) => {
      const eqIdx = match.search(/[=:]/);
      return match.slice(0, eqIdx + 1) + ' [REDACTED]';
    },
  );

  // Truncate
  if (result.length > maxLen) {
    result = result.slice(0, maxLen);
  }

  return result;
}
