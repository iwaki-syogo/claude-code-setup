import { describe, it, expect } from 'vitest';
import {
  isPrivateIP,
  isAllowedUrl,
  resolveToolForUrl,
  normalizeS3Url,
  sanitizeStderr,
} from '../../src/lib/url';

describe('isPrivateIP', () => {
  it('returns true for 127.0.0.1 (loopback)', () => {
    expect(isPrivateIP('127.0.0.1')).toBe(true);
  });

  it('returns true for 10.0.0.1 (Class A private)', () => {
    expect(isPrivateIP('10.0.0.1')).toBe(true);
  });

  it('returns true for 172.16.0.1 (Class B private)', () => {
    expect(isPrivateIP('172.16.0.1')).toBe(true);
  });

  it('returns true for 192.168.1.1 (Class C private)', () => {
    expect(isPrivateIP('192.168.1.1')).toBe(true);
  });

  it('returns true for ::1 (IPv6 loopback)', () => {
    expect(isPrivateIP('::1')).toBe(true);
  });

  it('returns true for fd00::1 (IPv6 unique local)', () => {
    expect(isPrivateIP('fd00::1')).toBe(true);
  });

  it('returns false for 8.8.8.8 (public IP)', () => {
    expect(isPrivateIP('8.8.8.8')).toBe(false);
  });

  it('returns false for 2001:db8::1 (public IPv6)', () => {
    expect(isPrivateIP('2001:db8::1')).toBe(false);
  });
});

describe('isAllowedUrl', () => {
  it('allows youtube.com URL', () => {
    expect(isAllowedUrl('https://www.youtube.com/watch?v=dQw4w9WgXcQ')).toBe(true);
  });

  it('allows youtu.be URL', () => {
    expect(isAllowedUrl('https://youtu.be/dQw4w9WgXcQ')).toBe(true);
  });

  it('allows *.s3.amazonaws.com URL', () => {
    expect(isAllowedUrl('https://my-bucket.s3.amazonaws.com/video.mp4')).toBe(true);
  });

  it('rejects example.com', () => {
    expect(isAllowedUrl('https://example.com/video.mp4')).toBe(false);
  });

  it('rejects private IP URL', () => {
    expect(isAllowedUrl('http://192.168.1.1/video.mp4')).toBe(false);
  });

  it('rejects ftp:// protocol', () => {
    expect(isAllowedUrl('ftp://example.com/video.mp4')).toBe(false);
  });
});

describe('resolveToolForUrl', () => {
  it('returns yt-dlp for YouTube URL', () => {
    expect(resolveToolForUrl('https://www.youtube.com/watch?v=abc123')).toBe('yt-dlp');
  });

  it('returns aws for S3 HTTPS URL', () => {
    expect(resolveToolForUrl('https://bucket.s3.amazonaws.com/key.mp4')).toBe('aws');
  });

  it('returns aws for s3:// URL', () => {
    expect(resolveToolForUrl('s3://bucket/key.mp4')).toBe('aws');
  });
});

describe('normalizeS3Url', () => {
  it('converts https://bucket.s3.amazonaws.com/key to s3://bucket/key', () => {
    expect(normalizeS3Url('https://my-bucket.s3.amazonaws.com/path/video.mp4')).toBe(
      's3://my-bucket/path/video.mp4',
    );
  });

  it('passes through s3:// URLs unchanged', () => {
    expect(normalizeS3Url('s3://bucket/key.mp4')).toBe('s3://bucket/key.mp4');
  });
});

describe('sanitizeStderr', () => {
  it('redacts AWS_ACCESS_KEY_ID values', () => {
    const input = 'AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE something';
    const result = sanitizeStderr(input);
    expect(result).not.toContain('AKIAIOSFODNN7EXAMPLE');
    expect(result).toMatch(/\[REDACTED\]/);
  });

  it('redacts Authorization: Bearer tokens', () => {
    const input = 'Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9';
    const result = sanitizeStderr(input);
    expect(result).not.toContain('eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9');
    expect(result).toMatch(/\[REDACTED\]/);
  });

  it('truncates output exceeding 500 characters', () => {
    const longInput = 'a'.repeat(600);
    const result = sanitizeStderr(longInput, 500);
    expect(result.length).toBeLessThanOrEqual(500);
  });
});
