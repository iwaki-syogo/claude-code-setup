import { describe, it, expect } from 'vitest';
import {
  resolveToolForDestination,
  parseDestination,
} from '../../src/lib/destination';

describe('resolveToolForDestination', () => {
  it('returns aws for s3://bucket/key', () => {
    expect(resolveToolForDestination('s3://my-bucket/path/video.mp4')).toBe('aws');
  });

  it('returns rclone for drive:folder', () => {
    expect(resolveToolForDestination('drive:uploads/video.mp4')).toBe('rclone');
  });
});

describe('parseDestination', () => {
  it('parses s3://bucket/key correctly', () => {
    const result = parseDestination('s3://my-bucket/path/video.mp4');
    expect(result.tool).toBe('aws');
    expect(result.bucket).toBe('my-bucket');
    expect(result.key).toBe('path/video.mp4');
    expect(result.raw).toBe('s3://my-bucket/path/video.mp4');
  });

  it('parses drive:folder correctly', () => {
    const result = parseDestination('drive:uploads/video.mp4');
    expect(result.tool).toBe('rclone');
    expect(result.remote).toBe('drive');
    expect(result.path).toBe('uploads/video.mp4');
    expect(result.raw).toBe('drive:uploads/video.mp4');
  });

  it('throws on ftp:// destination', () => {
    expect(() => parseDestination('ftp://example.com/file')).toThrow();
  });

  it('throws on gs:// destination', () => {
    expect(() => parseDestination('gs://bucket/key')).toThrow();
  });

  it('throws on empty string', () => {
    expect(() => parseDestination('')).toThrow();
  });
});
